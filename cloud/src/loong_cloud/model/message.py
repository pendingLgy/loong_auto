"""message 表模型。"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class MessageModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    user_id: str
    session_id: str
    provider: str | None = None
    model: str | None = None
    message_id: str | None = None
    parent_message_id: str | None = None
    created: int | None = None
    role: str
    raw: Any = None
    finish_reason: str | None = None
    status: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    content: str
    tool_calls: Any = None
    tool_call_id: str | None = None
    tool_call_messages: Any = None
    remote_tool_calls: Any = None
    created_at: datetime


@dataclass(frozen=True)
class MessageRecord:
    id: int
    tenant_id: int
    user_id: int
    session_id: str
    provider: str | None
    model: str | None
    parent_message_id: str | None
    message_id: str | None
    created: int | None
    role: Any
    raw: Any
    finish_reason: str | None
    status: Any
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    content: str
    tool_calls: Any
    tool_call_id: str | None
    tool_call_messages: Any
    remote_tool_calls: Any
    created_at: datetime
