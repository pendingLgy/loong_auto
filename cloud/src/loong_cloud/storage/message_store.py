"""消息与会话上下文持久化。"""

import time
from dataclasses import asdict
from typing import Any, List

from agent.message_handler import complete_tool_messages
from loong_contracts.agent.models import Message, ToolDetail
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.request.message import AddMessageRequest
from loong_contracts.response.base import BasePageResponse
from loong_contracts.response.message import RawMessageResponse
from loong_contracts.utils.datetime_util import utcnow
from sqlalchemy import and_, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from loong_cloud import schema
from loong_cloud.core.exceptions import StorageError
from loong_cloud.db.db_proxy import AsyncDatabaseProxy
from loong_cloud.model import MessageRecord, ToolExecutionRecord, ToolStatusUpdate
from loong_cloud.utils.messages_utils import assemble_messages_by_parent
from loong_cloud.utils.snowflake import next_id


class MessageStore:
    def __init__(self, db_proxy: AsyncDatabaseProxy):
        self.db = db_proxy
        self.message_table = schema.GLOBAL_TABLES.message
        self.session_message_table = schema.GLOBAL_TABLES.session_message
        self.workspace_table = schema.GLOBAL_TABLES.workspace
        self.tool_execution_table = schema.GLOBAL_TABLES.tool_execution

    async def _save_tool_execution_records(
        self,
        session: AsyncSession,
        tool_execution_values: dict[str, ToolExecutionRecord],
    ) -> None:
        """保存或更新工具执行记录。"""
        for execution_value in tool_execution_values.values():
            where = (
                self.tool_execution_table.c.tenant_id == execution_value.tenant_id,
                self.tool_execution_table.c.user_id == execution_value.user_id,
                self.tool_execution_table.c.session_id == execution_value.session_id,
                self.tool_execution_table.c.tool_call_id == execution_value.tool_call_id,
            )
            existing = (
                await session.execute(select(self.tool_execution_table).where(*where))
            ).mappings().first()
            if existing:
                update_values = {
                    "parent_message_id": execution_value.parent_message_id,
                }
                if (
                    execution_value.run_status == ToolRunStatus.SUCCESS
                    or existing["run_status"] == ToolRunStatus.PENDING.value
                ):
                    update_values.update({
                        "approval_status": execution_value.approval_status.value,
                        "run_status": execution_value.run_status.value,
                        "completed_at": execution_value.completed_at,
                    })
                await session.execute(
                    update(self.tool_execution_table).where(*where).values(**update_values)
                )
            else:
                await session.execute(insert(self.tool_execution_table).values(
                    id=next_id(),
                    tenant_id=execution_value.tenant_id,
                    user_id=execution_value.user_id,
                    session_id=execution_value.session_id,
                    parent_message_id=execution_value.parent_message_id,
                    tool_call_id=execution_value.tool_call_id,
                    approval_status=execution_value.approval_status.value,
                    run_status=execution_value.run_status.value,
                    created_at=execution_value.created_at,
                    completed_at=execution_value.completed_at,
                ))

    async def _update_tool_execution_statuses(
        self,
        session: AsyncSession,
        tool_status_updates: dict[str, ToolStatusUpdate],
    ) -> None:
        """tool_called 消息触发工具执行状态更新。"""
        for status_value in tool_status_updates.values():
            where = (
                self.tool_execution_table.c.tenant_id == status_value.tenant_id,
                self.tool_execution_table.c.user_id == status_value.user_id,
                self.tool_execution_table.c.session_id == status_value.session_id,
                self.tool_execution_table.c.tool_call_id == status_value.tool_call_id,
            )
            await session.execute(
                update(self.tool_execution_table).where(*where).values(
                    approval_status=status_value.approval_status.value,
                    run_status=status_value.run_status.value,
                    completed_at=status_value.completed_at,
                )
            )

    async def _upsert_session_message(
        self,
        db_session: AsyncSession,
        session_id: str,
        tenant_id: int,
        user_id: int,
        workspace_id: int,
        messages: list[Message],
        provider:str
    ) -> list[Message]:
        """追加会话消息并返回按历史顺序合并后的完整消息数组。"""

        history = (
            (
                await db_session.execute(
                    select(self.session_message_table).where(
                        self.session_message_table.c.tenant_id == tenant_id,
                        self.session_message_table.c.user_id == user_id,
                        self.session_message_table.c.session_id == session_id,
                        self.session_message_table.c.workspace_id == workspace_id,
                        self.session_message_table.c.is_deleted == 0,
                    )
                )
            )
            .mappings()
            .first()
        )

        history_messages = [Message.model_validate(item) for item in (history["messages"] or [])] if history else []
        latest_messages = [*history_messages, *messages]

        serialized = [message.model_dump(mode="json") for message in latest_messages]
        values = {
            "messages": serialized,
            "message_count": len(latest_messages),
            "message_size_kb": max(1, len(str(serialized).encode("utf-8")) // 1024),
            "version": (history["version"] or 0) + 1,
        }

        await db_session.execute(update(self.session_message_table).where(self.session_message_table.c.id == history["id"]).values(**values))
        return latest_messages

    async def add_message(self, request: AddMessageRequest, *, tool_detail: ToolDetail | None = None) -> list[Message] | None:
        tenant_id = request.tenant_id
        user_id = request.user_id
        session_id = request.session_id
        message_requests = request.messages
        parent_message_id = request.parent_message_id

        llm = request.llm

        workspace_id = request.workspace_id

        values_list = []
        tool_execution_values: dict[str, ToolExecutionRecord] = {}
        tool_status_updates: dict[str, ToolStatusUpdate] = {}
        add_session_message: List[Message] = []

        async with self.db.session() as session:

            workspace_total = await session.scalar(
                select(func.count())
                .select_from(self.workspace_table)
                .where(self.workspace_table.c.tenant_id == tenant_id,
                       self.workspace_table.c.user_id == user_id,
                       self.workspace_table.c.id == workspace_id,
                       self.workspace_table.c.is_deleted == 0)
            )
            if workspace_total != 1:
                raise StorageError("工作目录为空")

            session_total = await session.scalar(
                select(func.count())
                .select_from(self.session_message_table)
                .where(
                    self.session_message_table.c.tenant_id == tenant_id,
                    self.session_message_table.c.user_id == user_id,
                    self.session_message_table.c.session_id == session_id,
                    self.session_message_table.c.is_deleted == 0,
                )
            )
            if session_total != 1:
                raise StorageError("会话为空")

            for message_request in message_requests:
                where = (
                    self.message_table.c.tenant_id == tenant_id,
                    self.message_table.c.user_id == user_id,
                    self.message_table.c.session_id == session_id,
                    self.message_table.c.message_id == message_request.id,
                )

                total = await session.scalar(
                    select(func.count()).select_from(self.message_table).where(*where))

                if total and total > 0:
                    continue
                
                created_at_value = utcnow()
                now_time_second = (time.time_ns() // 1_000_000)

                message = message_request.model_copy(deep=True)
                message.provider = llm.provider
                message.created = message_request.created if message_request.created and message_request.created >= now_time_second else now_time_second
                add_session_message.append(message)

                tool_detail_json = (
                    tool_detail.model_dump(
                        mode="json",
                    )
                    if tool_detail
                    else {}
                )

                tool_calls = [tc.model_dump(mode="json") if hasattr(tc, "model_dump") else dict(tc)
                              for tc in message.tool_calls] if message.tool_calls else None

                # find tool called
                if message.status == GlobalMessageStatus.TOOL_CALLED and message.tool_call_id:
                    self._find_tool_called(message=message, session_id=session_id,
                                           tenant_id=tenant_id, user_id=user_id,
                                           tool_status_updates=tool_status_updates)

                if tool_calls:
                    self._find_tool_calling(message=message, session_id=session_id,
                                            tenant_id=tenant_id,
                                            user_id=user_id, tool_detail_json=tool_detail_json,
                                            tool_execution_values=tool_execution_values)

                tool_call_messages = tool_detail_json.get("tool_call_messages") or []
                remote_tool_calls = tool_detail_json.get("remote_tool_calls") or []

                value = MessageRecord(
                    id=next_id(),
                    tenant_id=tenant_id,
                    user_id=user_id,
                    session_id=session_id,
                    provider=llm.provider,
                    model=llm.model,
                    parent_message_id=parent_message_id,
                    message_id=message.id,
                    created=message.created,
                    role=message.role,
                    raw=message.raw,
                    finish_reason=message.finish_reason,
                    status=message.status,
                    input_tokens=message.input_tokens,
                    output_tokens=message.output_tokens,
                    total_tokens=message.total_tokens,
                    content=message.content,
                    tool_calls=tool_calls,
                    tool_call_id=message.tool_call_id,
                    tool_call_messages=tool_call_messages,
                    remote_tool_calls=remote_tool_calls,
                    created_at=created_at_value,
                )

                values_list.append(value)

        if len(values_list) == 0:
            return None

        async with self.db.session() as session:
            await session.execute(
                insert(self.message_table),
                [asdict(value) for value in values_list],
            )
            await self._save_tool_execution_records(session, tool_execution_values)
            await self._update_tool_execution_statuses(session, tool_status_updates)
            return await self._upsert_session_message(db_session=session,
                                                      session_id=session_id,
                                                      tenant_id=tenant_id,
                                                      user_id=user_id,
                                                      workspace_id=workspace_id,
                                                      messages=add_session_message,
                                                      provider=llm.provider)

    def _find_tool_calling(self,
                           message: Message,
                           session_id: str | None,
                           tenant_id: int | None,
                           user_id: int | None,
                           tool_detail_json: dict[str, Any] | dict[Any, Any],
                           tool_execution_values: dict[str, ToolExecutionRecord],
                           ):

        tool_calls = tool_detail_json.get("tool_calls") or []
        tool_call_messages = tool_detail_json.get("tool_call_messages") or []

        completed_tool_ids = {
            str(item.get("tool_call_id"))
            for item in tool_call_messages
            if isinstance(item, dict) and item.get("tool_call_id")
        }

        execution_calls = (
            tool_calls
            if message.role == GlobalMessageRole.ASSISTANT and message.id
            else []
        )

        for call in execution_calls:
            if not isinstance(call, dict):
                continue
            tool_call_id = call.get("id")
            if not tool_call_id:
                continue
            completed = str(tool_call_id) in completed_tool_ids
            tool_execution_values[str(tool_call_id)] = ToolExecutionRecord(
                tenant_id=tenant_id,
                user_id=user_id,
                session_id=session_id,
                parent_message_id=message.id,
                tool_call_id=str(tool_call_id),
                approval_status=(
                    ToolApprovalStatus.APPROVED
                    if completed else ToolApprovalStatus.PENDING
                ),
                run_status=(
                    ToolRunStatus.SUCCESS
                    if completed else ToolRunStatus.PENDING
                ),
                created_at=utcnow(),
                completed_at=utcnow() if completed else None,
            )

    def _find_tool_called(self, message: Message,
                           session_id: str | None,
                           tenant_id: int | None,
                           user_id: int | None,
                           tool_status_updates: dict[str, ToolStatusUpdate],
                           ):
        if message.approval_status is None:
            message.approval_status = ToolApprovalStatus.APPROVED
        if message.run_status is None:
            message.run_status = ToolRunStatus.SUCCESS

        tool_status_updates[str(message.tool_call_id)] = ToolStatusUpdate(
            tenant_id=tenant_id,
            user_id=user_id,
            session_id=session_id,
            tool_call_id=str(message.tool_call_id),
            approval_status=message.approval_status,
            run_status=message.run_status,
            completed_at=(
                utcnow()
                if message.run_status in {ToolRunStatus.SUCCESS, ToolRunStatus.FAILED}
                else None
            ),
        )

    async def load_history_message(self,session_id:str, tenant_id:int, user_id:int, workspace_id:int, provider:str ) -> list[Message] | None:
        async with self.db.session() as db_session:
            history = (
                (
                    await db_session.execute(
                        select(self.session_message_table).where(
                            self.session_message_table.c.tenant_id == tenant_id,
                            self.session_message_table.c.user_id == user_id,
                            self.session_message_table.c.session_id == session_id,
                            self.session_message_table.c.workspace_id == workspace_id,
                            self.session_message_table.c.is_deleted == 0,
                        )
                    )
                )
                .mappings()
                .first()
            )

            history_messages = [Message.model_validate(item) for item in
                                (history["messages"] or [])] if history else []

            new_messages, supplemented = complete_tool_messages(history_messages,provider)

            if supplemented:
                serialized = [message.model_dump(mode="json") for message in new_messages]
                values = {
                    "messages": serialized,
                    "message_count": len(new_messages),
                    "message_size_kb": max(1, len(str(serialized).encode("utf-8")) // 1024),
                    "version": (history["version"] or 0) + 1,
                }

                await db_session.execute(update(self.session_message_table).where(self.session_message_table.c.id == history["id"]).values(**values))

            return new_messages

    async def list_messages(self, tenant_id: int, user_id: int, session_id: str, page: int = 1, page_size: int = 20) -> BasePageResponse[RawMessageResponse]:
        page = max(page, 1)
        page_size = max(min(page_size, 100), 1)
        base_where = (self.message_table.c.tenant_id == tenant_id, self.message_table.c.user_id == user_id, self.message_table.c.session_id == session_id)
        # 分页只统计数据行中的 user / assistant，工具结果作为子消息追加到当前页。
        where = (
            *base_where,
            or_(
                self.message_table.c.parent_message_id.is_(None),
                self.message_table.c.parent_message_id == "",
            ),
            self.message_table.c.role.in_(
                [
                    GlobalMessageRole.USER.value,
                    GlobalMessageRole.ASSISTANT.value,
                ]
            ),
            self.message_table.c.status.notin_(
                [
                    GlobalMessageStatus.THINKING_END.value,
                ]
            ),
        )

        async with self.db.session() as session:
            total = await session.scalar(
                select(func.count()).select_from(self.message_table).where(*where))
            rows = (await session.execute(select(self.message_table).where(*where).order_by(
                self.message_table.c.id.desc()).offset((page - 1) * page_size).limit(
                page_size))).mappings().all()

            parent_message_ids = [row["message_id"] for row in rows if row["message_id"]]
            child_rows = []
            if parent_message_ids:
                child_rows = (
                    (
                        await session.execute(
                            select(self.message_table).where(
                                *base_where,
                                self.message_table.c.parent_message_id.in_(parent_message_ids),
                            )
                        )
                    )
                    .mappings()
                    .all()
                )

        new_rows = [RawMessageResponse.model_validate(row) for row in rows]
        new_child = [RawMessageResponse.model_validate(row) for row in child_rows]

        return BasePageResponse(rows=new_rows, child=new_child, msg=f"row:{len(rows)} child:{len(child_rows)}", total=total, page=page, page_size=page_size)

    async def _attach_tool_execution_statuses(
        self,
        tenant_id: int,
        user_id: int,
        session_id: str,
        rows: list[RawMessageResponse],
    ) -> list[RawMessageResponse]:
        """把工具执行表的审核状态与运行状态附加到工具结果消息。"""
        targets: list[tuple[str, str, RawMessageResponse]] = []
        keys: set[tuple[str, str]] = set()
        for row in rows:
            row_parent_id = str(row.message_id)
            for tool_message in row.tool_call_messages or []:
                if not tool_message.tool_call_id:
                    continue
                parent_message_id = str(tool_message.parent_message_id or row_parent_id)
                tool_call_id = str(tool_message.tool_call_id)
                key = (parent_message_id, tool_call_id)
                keys.add(key)
                targets.append((parent_message_id, tool_call_id, tool_message))
        if not targets:
            return rows

        async with self.db.session() as session:
            execution_rows = (
                await session.execute(
                    select(self.tool_execution_table).where(
                        self.tool_execution_table.c.tenant_id == tenant_id,
                        self.tool_execution_table.c.user_id == user_id,
                        self.tool_execution_table.c.session_id == session_id,
                        or_(*[
                            and_(
                                self.tool_execution_table.c.parent_message_id == parent_message_id,
                                self.tool_execution_table.c.tool_call_id == tool_call_id,
                            )
                            for parent_message_id, tool_call_id in keys
                        ]),
                    )
                )
            ).mappings().all()

        status_by_key = {
            (str(item["parent_message_id"]), str(item["tool_call_id"])): item
            for item in execution_rows
        }
        for parent_message_id, tool_call_id, tool_message in targets:
            status = status_by_key.get((parent_message_id, tool_call_id))
            if status is None:
                continue
            tool_message.approval_status = ToolApprovalStatus(status["approval_status"])
            tool_message.run_status = ToolRunStatus(status["run_status"])
        return rows

    async def list_tree_message(self, tenant_id: int, user_id: int, session_id: str,
                                page: int = 1, page_size: int = 20) -> BasePageResponse[RawMessageResponse]:
        """分页查询消息，并将工具结果子消息合并到父消息。"""
        result = await self.list_messages(tenant_id, user_id, session_id, page, page_size)
        rows = assemble_messages_by_parent(result.rows or [], result.child or [])
        rows = await self._attach_tool_execution_statuses(tenant_id, user_id, session_id, rows)
        return BasePageResponse(
            rows=rows,
            child=[],
            msg=result.msg,
            total=result.total,
            page=result.page,
            page_size=result.page_size,
        )
