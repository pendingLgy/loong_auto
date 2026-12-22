"""workspace 表模型。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class WorkspaceModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    user_id: str
    name: str | None = None
    path: str
    is_deleted: int
    created_at: datetime
    updated_at: datetime | None = None
