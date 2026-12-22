"""session_message 表模型。"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class SessionMessageModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    session_id: str
    user_id: str
    session_title: str | None = None
    workspace_id: int | None = None
    version: int
    message_count: int
    message_size_kb: int
    messages: Any
    context_compressed: int
    context_summary: str | None = None
    context_compression_version: str | None = None
    is_archived: int
    is_deleted: int
    created_at: datetime
