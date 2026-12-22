"""工具执行记录响应模型。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.response.base import BigIntId


class ToolExecutionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: BigIntId
    tenant_id: BigIntId
    user_id: BigIntId
    session_id: str
    parent_message_id: str
    tool_call_id: str
    approval_status: ToolApprovalStatus
    run_status: ToolRunStatus
    created_at: datetime | None = None
    completed_at: datetime | None = None
