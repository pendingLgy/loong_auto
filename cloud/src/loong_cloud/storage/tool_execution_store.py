"""工具执行记录持久化。"""

from datetime import datetime

from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.response.tool_execution import ToolExecutionResponse
from loong_contracts.utils.datetime_util import utcnow
from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

from loong_cloud import schema
from loong_cloud.core.exceptions import StorageError
from loong_cloud.db.db_proxy import AsyncDatabaseProxy
from loong_cloud.utils.snowflake import next_id

_TERMINAL_RUN_STATUSES = {ToolRunStatus.SUCCESS, ToolRunStatus.FAILED}


class ToolExecutionStore:
    def __init__(self, db_proxy: AsyncDatabaseProxy):
        self.db = db_proxy
        self.table = schema.GLOBAL_TABLES.tool_execution

    async def get(self, tenant_id: int, user_id: int, execution_id: int) -> ToolExecutionResponse | None:
        where = (
            self.table.c.tenant_id == tenant_id,
            self.table.c.user_id == user_id,
            self.table.c.id == execution_id,
        )
        async with self.db.session() as session:
            row = (await session.execute(select(self.table).where(*where))).mappings().first()
        return ToolExecutionResponse.model_validate(row) if row else None

    async def create(
        self,
        tenant_id: int,
        user_id: int,
        *,
        session_id: str,
        parent_message_id: str,
        tool_call_id: str,
        approval_status: ToolApprovalStatus = ToolApprovalStatus.PENDING,
        run_status: ToolRunStatus = ToolRunStatus.PENDING,
        completed_at: datetime | None = None,
    ) -> ToolExecutionResponse:
        now = utcnow()
        if completed_at is None and run_status in _TERMINAL_RUN_STATUSES:
            completed_at = now
        execution_id = next_id()
        values = {
            "id": execution_id,
            "tenant_id": tenant_id,
            "user_id": user_id,
            "session_id": session_id,
            "parent_message_id": parent_message_id,
            "tool_call_id": tool_call_id,
            "approval_status": approval_status.value,
            "run_status": run_status.value,
            "created_at": now,
            "completed_at": completed_at,
        }
        try:
            async with self.db.session() as session:
                await session.execute(insert(self.table).values(**values))
        except IntegrityError as exc:
            raise StorageError("工具执行记录已存在") from exc
        return ToolExecutionResponse(
            id=execution_id,
            tenant_id=tenant_id,
            user_id=user_id,
            session_id=session_id,
            parent_message_id=parent_message_id,
            tool_call_id=tool_call_id,
            approval_status=approval_status,
            run_status=run_status,
            created_at=now,
            completed_at=completed_at,
        )

    async def update(
        self,
        tenant_id: int,
        user_id: int,
        execution_id: int,
        *,
        parent_message_id: str | None = None,
        tool_call_id: str | None = None,
        approval_status: ToolApprovalStatus | None = None,
        run_status: ToolRunStatus | None = None,
        completed_at: datetime | None = None,
        completed_at_set: bool = False,
    ) -> ToolExecutionResponse:
        existing = await self.get(tenant_id, user_id, execution_id)
        if existing is None:
            raise StorageError("工具执行记录不存在")

        values: dict = {}
        if parent_message_id is not None:
            values["parent_message_id"] = parent_message_id
        if tool_call_id is not None:
            values["tool_call_id"] = tool_call_id
        if approval_status is not None:
            values["approval_status"] = approval_status.value
        if run_status is not None:
            values["run_status"] = run_status.value
            if not completed_at_set:
                completed_at = utcnow() if run_status in _TERMINAL_RUN_STATUSES else None
        if completed_at_set or run_status is not None:
            values["completed_at"] = completed_at

        if values:
            where = (
                self.table.c.tenant_id == tenant_id,
                self.table.c.user_id == user_id,
                self.table.c.id == execution_id,
            )
            try:
                async with self.db.session() as session:
                    await session.execute(update(self.table).where(*where).values(**values))
            except IntegrityError as exc:
                raise StorageError("工具调用记录已存在") from exc
        updated = await self.get(tenant_id, user_id, execution_id)
        if updated is None:
            raise StorageError("工具执行记录不存在")
        return updated
