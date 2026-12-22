"""tool_execution 表模型。"""

from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus


class ToolExecutionModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    user_id: str
    session_id: str
    parent_message_id: str
    tool_call_id: str
    approval_status: ToolApprovalStatus
    run_status: ToolRunStatus
    created_at: datetime
    completed_at: datetime | None = None


@dataclass(frozen=True)
class ToolStatusUpdate:
    tenant_id: int
    user_id: int
    session_id: str
    tool_call_id: str
    approval_status: ToolApprovalStatus
    run_status: ToolRunStatus
    completed_at: datetime | None


@dataclass(frozen=True)
class ToolExecutionRecord:
    tenant_id: int
    user_id: int
    session_id: str
    parent_message_id: str
    tool_call_id: str
    approval_status: ToolApprovalStatus
    run_status: ToolRunStatus
    created_at: datetime
    completed_at: datetime | None
