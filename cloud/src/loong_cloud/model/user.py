"""user / login_log 表模型。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class UserModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    user_id: str | None = None
    role: str | None = None
    name: str | None = None
    username: str | None = None
    email: str | None = None
    phone: str | None = None
    password_hash: str | None = None
    status: int
    is_deleted: int
    created_at: datetime
    updated_at: datetime


class LoginLogModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    user_id: int | None = None
    username: str | None = None
    status: int
    msg: str | None = None
    ip: str | None = None
    user_agent: str | None = None
    location: str | None = None
    login_time: datetime
