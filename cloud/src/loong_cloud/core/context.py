"""上下文只绑定到单次 Request；凭证不持久化。"""
from dataclasses import dataclass, field

from agent.supply.supplier import ModelSupplier
from loong_contracts.response.login import UserInfoResponse


@dataclass(frozen=True)
class RequestContext:
    supplier: ModelSupplier

    tenant_id: int
    user_id: int
    identity: UserInfoResponse
    access_token: str = ""
    platform: str = ""


