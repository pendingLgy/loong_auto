from datetime import datetime
from typing import Any

from pydantic import BaseModel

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
    tool_calls: list[dict[str, Any]] | None = None
    tool_call_id: str | None = None
    tool_call_messages: list[dict[str, Any]] | None = None
    remote_tool_calls: list[dict[str, Any]] | None = None
    created_at: datetime

