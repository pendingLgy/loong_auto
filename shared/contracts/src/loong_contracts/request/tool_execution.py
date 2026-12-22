"""工具执行记录接口请求模型。"""

from datetime import datetime

from pydantic import BaseModel, Field

from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus


class UpdateToolExecutionRequest(BaseModel):
    parent_message_id: str | None = Field(default=None, max_length=128, description="父消息 ID")
    tool_call_id: str | None = Field(default=None, max_length=128, description="工具调用 ID")
    approval_status: ToolApprovalStatus | None = None
    run_status: ToolRunStatus | None = None
    completed_at: datetime | None = None
