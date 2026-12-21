from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Protocol, Sequence


class FailureStrategy(str, Enum):
    RETRY = "retry"
    RETURN_DIRECT = "return_direct"


class FlowStatus(str, Enum):
    COMPLETED = "completed"
    AWAITING_AGENT = "awaiting_agent"
    RETURNED_DIRECT = "returned_direct"
    FAILED = "failed"


@dataclass
class FieldRule:
    selectors: List[str]
    attr: str = "text"
    transform: Optional[str] = None
    required: bool = True


@dataclass
class FillRule:
    selectors: List[str]
    value: str
    clear_first: bool = True
    required: bool = True
    secret: bool = False


@dataclass
class ClickActionRule:
    selectors: List[str]
    hover_first: bool = False
    url_pattern: Optional[str] = None
    method: Optional[str] = None
    timeout_ms: int = 10000
    parse_json: bool = True
    required: bool = True
    response_var: Optional[str] = None
    parent_click_selectors: Optional[List[str]] = None


@dataclass
class FailurePolicy:
    strategy: FailureStrategy = FailureStrategy.RETURN_DIRECT
    retry_count: int = 0


@dataclass
class CookiePolicy:
    load: bool = False
    save: bool = False
    domains: List[str] = field(default_factory=list)
    names: List[str] = field(default_factory=list)
    require_present: List[str] = field(default_factory=list)
    on_missing: str = "return_direct"  # return_direct | hold_for_human | continue


@dataclass
class LocalStoragePolicy:
    load: bool = False
    save: bool = False
    origins: List[str] = field(default_factory=list)
    keys: List[str] = field(default_factory=list)
    reload_after: bool = False

@dataclass
class SseRule:
    """节点级 SSE 流捕获配置"""

    url_pattern: str
    method: Optional[str] = None
    wait_close: bool = True
    timeout_ms: int = 60000
    wait_stream_timeout_ms: int = 10000
    response_var: Optional[str] = None


@dataclass
class FlowNodeConfig:
    node_id: str
    node_name: str
    url: Optional[str] = None
    reload: bool = False
    fill_rules: Optional[Dict[str, FillRule]] = None
    extract_rules: Optional[Dict[str, FieldRule]] = None
    click_action: Optional[ClickActionRule] = None
    sse: Optional[SseRule] = None  # 如 {"url_pattern": "/api/chat/stream", "wait_close": True, "timeout_ms": 60000, "response_var": "chat_sse"}
    extract_prompt: Optional[str] = None
    continue_on_success: bool = True
    on_failure: FailurePolicy = field(default_factory=FailurePolicy)
    cookies: CookiePolicy = field(default_factory=CookiePolicy)
    local_storage: LocalStoragePolicy = field(default_factory=LocalStoragePolicy)

@dataclass
class FlowSpeedConfig:
    """全局/节点级执行速度与节奏配置"""

    speed: float = 1.0          # 速率倍率：>1 更快，<1 更慢（用于缩放默认停顿）
    action_delay_ms: int = 1000    # 填值/点击等动作后的停顿（毫秒）
    after_delay_ms: int = 1000     # 节点收口后的额外停顿（毫秒）


@dataclass
class SessionPersistenceConfig:
    storage_dir: str = "./session_cookies"
    default_domain_allowlist: List[str] = field(default_factory=list)
    cookie_ttl_seconds: int = 3600
    atomic_write: bool = True


@dataclass
class FlowConfig:
    flow_name: str
    version: str
    description: str = ""
    web_url: str = ""
    session_persistence: SessionPersistenceConfig = field(default_factory=SessionPersistenceConfig)
    speed: FlowSpeedConfig = field(default_factory=FlowSpeedConfig)
    nodes: List[FlowNodeConfig] = field(default_factory=list)


@dataclass
class CookieRecord:
    name: str
    value: str
    domain: str
    path: str = "/"
    expires: Optional[float] = None
    http_only: bool = False


@dataclass
class AgentResumePayload:
    """外部 Agent 执行完 extract_prompt 后回传的数据"""

    resume_token: str
    data: Dict[str, Any] = field(default_factory=dict)


class BrowserSessionPort(Protocol):
    """常驻浏览器槽位适配接口（导航、Cookie/localStorage 注入导出、规则抓取/填值/点击监听与内存态清理）"""

    async def navigate(self, session_id: str, url: str) -> None: ...

    async def load_cookies(self, session_id: str, cookies: List[CookieRecord]) -> None: ...

    async def dump_cookies(self, session_id: str) -> List[CookieRecord]: ...

    async def dump_local_storage(
        self,
        session_id: str,
        keys: Optional[Sequence[str]] = None,
        *,
        persist: bool = False,
    ) -> Dict[str, Any]: ...

    async def load_local_storage(
        self,
        session_id: str,
        data_by_origin: Optional[Dict[str, Dict[str, str]]] = None,
        *,
        keys: Optional[Sequence[str]] = None,
        origins: Optional[Sequence[str]] = None,
        from_disk: bool = False,
    ) -> None: ...

    async def extract_by_rules(
        self, session_id: str, rules: Dict[str, FieldRule], state_vars: Dict[str, Any]
    ) -> Dict[str, Any]: ...

    async def fill_by_rules(
        self, session_id: str, rules: Dict[str, FillRule], state_vars: Dict[str, Any]
    ) -> Dict[str, Any]: ...

    async def click_and_expect_response(
        self, web_url: str, session_id: str, rule: ClickActionRule, state_vars: Dict[str, Any]
    ) -> Dict[str, Any]: ...

    async def clear_memory_session(self, session_id: str) -> None: ...

    async def delete_session_storage(self, session_id: str) -> Dict[str, bool]: ...
