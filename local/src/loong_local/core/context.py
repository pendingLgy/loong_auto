"""上下文只绑定到单次 Request；凭证不持久化。"""
from dataclasses import dataclass, field

from httpx import Headers

from loong_cloud_client import CloudClient
from loong_local.loop.agent_loop import AgentLoop


@dataclass(frozen=True)
class SessionContext:
    client_id: str
    local_request_id: str
    authorization: str = field(repr=False)

    cloud_client: CloudClient
    agent_loop: AgentLoop

    tenant_id: str = ""
    user_id: str = ""
    platform: str = ""
    sub_id: str = ""
    user_token: str = ""

    def build_headers(self) -> Headers:
        headers = Headers()
        pairs = (
            ("Authorization", self.authorization),
            ("X-Client-ID", self.client_id),
            ("X-Local-Request-ID", self.local_request_id),
            ("X-Platform", self.platform),
            ("Content-type", "application/json"),
        )
        for name, value in pairs:
            if value and value.strip():
                headers[name] = value.strip()
        return headers
