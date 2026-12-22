"""工具执行记录表。"""

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Index,
    MetaData,
    String,
    Table,
    UniqueConstraint,
)


def tool_execution_table(metadata: MetaData, prefix: str = "") -> Table:
    """记录工具调用的审核状态、执行状态与完成时间。"""
    return Table(
        f"{prefix}tool_execution",
        metadata,
        Column("id", BigInteger, primary_key=True),
        Column("tenant_id", BigInteger, nullable=False),
        Column("user_id", String(64), nullable=False),
        Column("session_id", String(64), nullable=False),
        Column("parent_message_id", String(128), nullable=False, comment="父消息 ID"),
        Column("tool_call_id", String(128), nullable=False, comment="工具调用 ID"),
        Column("approval_status", String(32), nullable=False, default="pending",
               comment="审核状态：pending / approved / rejected"),
        Column("run_status", String(32), nullable=False, default="pending",
               comment="执行状态：pending / running / success / failed"),
        Column("created_at", DateTime(timezone=True), nullable=False, comment="创建时间"),
        Column("completed_at", DateTime(timezone=True), nullable=True, comment="执行完成时间"),
        UniqueConstraint(
            "tenant_id", "user_id", "session_id", "tool_call_id",
            name=f"{prefix}uq_tool_execution_tool_call_id",
        ),
        Index(
            f"{prefix}idx_tool_execution_parent_message",
            "tenant_id", "user_id", "session_id", "parent_message_id",
        ),
    )
