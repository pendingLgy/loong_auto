"""上下文只绑定到单次 Request；凭证不持久化。"""
from dataclasses import dataclass, field

from httpx import Headers
from loong_cloud_client import CloudClient
from loong_local.brige import CloudSSEBridge
from loong_local.executor import ToolExecutionScheduler

from loong_local.tools.tool_executor import ToolExecutor


@dataclass(frozen=True)
class SessionContext:
    client_id: str
    local_request_id: str
    authorization: str = field(repr=False)

    # 按本次连接策略派生的工具执行器；由 SessionMiddleware 从 app.state 注入。
    tool_executor: ToolExecutor
    cloud_client: CloudClient
    cloud_sse_bridge: CloudSSEBridge
    tool_execution_scheduler: ToolExecutionScheduler

    tenant_id: str | None = None
    user_id: str | None = None
    platform: str | None = None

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
