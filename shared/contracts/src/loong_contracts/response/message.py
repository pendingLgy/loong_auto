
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
    created: BigIntId | None = None
    role: str | None = None
    content: str | None = None
    status: str | None = None
    finish_reason: str | None = None
    tool_calls: list[dict] | None = None
    tool_call_messages: list[dict] | None = None
    remote_tool_calls: list[dict] | None = None
    tool_call_id: str | None = None


