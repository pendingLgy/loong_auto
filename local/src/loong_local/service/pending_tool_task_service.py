"""工具挂起任务持久化服务。"""
import json
from typing import Any

from loguru import logger
from loong_contracts.common.tool_constant import (
    ToolApprovalStatus,
    ToolRunStatus,
)
from loong_contracts.utils.datetime_util import utcnow
from sqlalchemy import delete, select, update

from loong_local import schema
from loong_local.db import AsyncSqliteDB
from loong_local.schema.model import PendingToolTaskModel


class PendingToolTaskService:
    def __init__(self, db: AsyncSqliteDB):
        self.db = db
        self.pending_tool_tasks_table = schema.GLOBAL_TABLES.pending_tool_tasks_table

    def _parse_request_data(self,raw: object) -> dict:
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
                return parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                logger.warning("Failed to parse request_data as JSON", exc_info=True)
                return {}
        return {}

    async def save_pending_task(
            self,
            tool_id: str,
            session_id: str,
            tool_name: str,
            description: str,
            request_data: dict[str, Any] | str,
            summary: str,
            dangerous: bool | None = False,
            risk_reason: str | None = None,
            parent_message_id: str | None = None,
            *,
            user_token: str,
            approval_status: ToolApprovalStatus,
            run_status: ToolRunStatus,
            result_content: str | None,
    ) -> None:
        if not user_token:
            raise ValueError("user_token 不能为空")
        request_json = json.dumps(request_data, ensure_ascii=False)
        now = utcnow()

        async with self.db.session(write=True) as session:
            # 2. 查询是否存在 (session_id, tool_id)
            stmt = select(self.pending_tool_tasks_table).where(
                (self.pending_tool_tasks_table.c.session_id == session_id) &
                (self.pending_tool_tasks_table.c.tool_id == tool_id) &
                (self.pending_tool_tasks_table.c.user_token == user_token)
            )
            result = await session.execute(stmt)
            existing = result.mappings().first()

            if existing:
                # 3. 已审批或已运行过的任务不能被重复 SSE 事件覆盖回 PENDING。
                if (
                    existing["approval_status"] != ToolApprovalStatus.PENDING.value
                    or existing["run_status"] != ToolRunStatus.PENDING.value
                ):
                    return

                update_stmt = (
                    update(self.pending_tool_tasks_table)
                    .where(
                        (self.pending_tool_tasks_table.c.session_id == session_id) &
                        (self.pending_tool_tasks_table.c.tool_id == tool_id) &
                        (self.pending_tool_tasks_table.c.user_token == user_token)
                    )
                    .values(
                        tool_name=tool_name,
                        request_data=request_json,
                        summary=summary,
                        dangerous=dangerous,
                        risk_reason=risk_reason or "",
                        parent_message_id=parent_message_id or None,
                        approval_status=approval_status.value,
                        run_status=run_status.value,
                        result_content=result_content,
                        updated_at=now
                    )
                )
                await session.execute(update_stmt)
            else:
                # 4. 不存在则插入
                insert_stmt = self.pending_tool_tasks_table.insert().values(
                    tool_id=tool_id,
                    session_id=session_id,
                    user_token=user_token,
                    tool_name=tool_name,
                    description=description,
                    request_data=request_json,
                    summary=summary,
                    dangerous=dangerous,
                    risk_reason=risk_reason or "",
                    parent_message_id=parent_message_id or None,
                    approval_status=approval_status.value,
                    run_status=run_status.value,
                    result_content=result_content,
                    created_at=now,
                    updated_at=now
                )
                await session.execute(insert_stmt)



    async def get_task(self, session_id: str, tool_id: str, *,
                       user_token: str | None) -> PendingToolTaskModel | None:
        """
        根据 tool_id 获取挂起任务的详细数据（用于恢复执行）。
        返回包含反序列化后 request_data 的字典。
        """
        async with self.db.session() as session:
            stmt = select(self.pending_tool_tasks_table).where(
                self.pending_tool_tasks_table.c.session_id == session_id,
                self.pending_tool_tasks_table.c.tool_id == tool_id,
                self.pending_tool_tasks_table.c.user_token == user_token,
            )
            result = await session.execute(stmt)
            row = result.mappings().first()

            if not row:
                return None

            data = dict(row)
            data["request_data"] = self._parse_request_data(data.get("request_data"))

            return PendingToolTaskModel.model_validate(data)

    async def update_status(
            self,
            session_id: str,
            tool_id: str,
            *,
            user_token: str,
            result: str | None,
            approval_status: ToolApprovalStatus | None = None,
            run_status: ToolRunStatus | None = None,
    ) -> None:
        """一次性更新审核状态和/或运行状态。"""
        values: dict[str, Any] = {}
        if approval_status is not None:
            values["approval_status"] = approval_status.value
        if run_status is not None:
            values["run_status"] = run_status.value
        if not values:
            return
        async with self.db.session(write=True) as session:
            stmt = (
                update(self.pending_tool_tasks_table)
                .where(
                    self.pending_tool_tasks_table.c.session_id == session_id,
                    self.pending_tool_tasks_table.c.tool_id == tool_id,
                    self.pending_tool_tasks_table.c.user_token == user_token,
                )
                .values(**values, result_content=result, updated_at=utcnow())
            )
            await session.execute(stmt)

    async def list_results(
            self,
            session_id: str,
            *,
            parent_message_id: str,
            user_token: str,
    ) -> list[PendingToolTaskModel]:
        """查询某个父消息下已保存的工具执行结果。"""
        where = (
            self.pending_tool_tasks_table.c.session_id == session_id,
            self.pending_tool_tasks_table.c.user_token == user_token,
            self.pending_tool_tasks_table.c.parent_message_id == parent_message_id
        )

        async with self.db.session() as session:
            rows = (await session.execute(
                select(self.pending_tool_tasks_table).where(*where)
                .order_by(self.pending_tool_tasks_table.c.id.asc())
            )).mappings().all()


        rows_dict:list[PendingToolTaskModel] = []
        for row in rows:
            data = dict(row)
            data["tool_call_status"] = data.get("run_status")
            data["summary"] = None
            data["request_data"] = None
            rows_dict.append(PendingToolTaskModel.model_validate(data))

        return rows_dict

    async def remove_task(self, session_id: str, tool_id: str, *,
                          user_token: str) -> None:
        """
        工具执行完成或被拒绝后，清理挂起任务记录。
        """
        async with self.db.session(write=True) as session:
            stmt = delete(self.pending_tool_tasks_table).where(
                self.pending_tool_tasks_table.c.session_id == session_id,
                self.pending_tool_tasks_table.c.tool_id == tool_id,
                self.pending_tool_tasks_table.c.user_token == user_token,
            )
            await session.execute(stmt)
