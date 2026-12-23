from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel

from loong_contracts.agent.models import ToolCall
from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.response.base import BigIntId


class RawMessageResponse(BaseModel):
    id: BigIntId
    tenant_id: BigIntId
    user_id: BigIntId
    session_id: str
    model: str | None = None
    message_id: str | None = None
    parent_message_id: str | None = None
    created: int | None = None
    role: str
    finish_reason: str | None = None
    status: str = "start"
    content: str = ""
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None
    tool_call_messages: list[RawMessageResponse] | None = None
    remote_tool_calls: list[ToolCall] | None = None
    thinking_messages: list[RawMessageResponse] | None = None
    stop_flag: bool | None = None
    approval_status: ToolApprovalStatus | None = None
    run_status: ToolRunStatus | None = None
    tool_tasks: list[dict[str, Any]] | None = None
    created_at: datetime
