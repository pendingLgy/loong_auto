"""Web 自动化流程的 Agent 工具定义（与执行引擎分离）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from loong_local.tools.base_tool import (
    ABSTool,
    BaseToolParameters,
    PathArgument,
    ToolContext,
    ToolExecutionError,
)
from loong_local.tools.security import PathPermission
from loong_local.tools.web_auto.auto_model import AgentResumePayload, FlowConfig
from loong_local.tools.web_auto.flow_tool import FlowExecutionEngine

# ---------------------------------------------------------------------------
# Agent Tool definition
# ---------------------------------------------------------------------------

_FLOW_ENGINE: Optional["FlowExecutionEngine"] = None
_FLOW_BROWSER: Any = None
_FLOW_HEADLESS: bool = True
_FLOW_CONFIG_ADAPTER = TypeAdapter(FlowConfig)


def load_flow_config(path: str | Path) -> FlowConfig:
    """读取并校验 FlowConfig JSON 文件。"""
    flow_path = Path(path).expanduser()
    if not flow_path.is_file():
        raise FileNotFoundError(f"FlowConfig 文件不存在: {flow_path}")
    try:
        with flow_path.open("r", encoding="utf-8") as stream:
            payload = json.load(stream)
    except json.JSONDecodeError as exc:
        raise ValueError(f"FlowConfig JSON 格式错误: {exc}") from exc
    try:
        return _FLOW_CONFIG_ADAPTER.validate_python(payload)
    except ValidationError as exc:
        raise ValueError(f"FlowConfig JSON 校验失败: {exc}") from exc


def _get_flow_engine(headless: bool) -> "FlowExecutionEngine":
    """Lazily create the long-lived browser/engine pair for Agent calls."""
    global _FLOW_ENGINE, _FLOW_BROWSER, _FLOW_HEADLESS
    if _FLOW_ENGINE is None:
        from loong_local.tools.web_auto.playwright_browser import PlaywrightBrowserSession

        _FLOW_HEADLESS = headless
        _FLOW_BROWSER = PlaywrightBrowserSession(
            headless=headless,
            channel="chromium",
        )
        _FLOW_ENGINE = FlowExecutionEngine(browser=_FLOW_BROWSER)
    return _FLOW_ENGINE


async def _close_flow_engine() -> None:
    global _FLOW_ENGINE, _FLOW_BROWSER
    browser = _FLOW_BROWSER
    _FLOW_ENGINE = None
    _FLOW_BROWSER = None
    if browser is not None:
        await browser.close()


class WebAutoFlowParameters(BaseToolParameters):
    """运行、续跑或清理 Web 自动化 FlowConfig。"""

    action: Literal["run", "resume", "clear_session", "close"] = Field(
        default="run",
        description="run=执行流程，resume=用 resume_token 续跑，clear_session=清理会话内存，close=关闭浏览器",
    )
    flow: str | None = Field(
        default=None,
        description="run/resume 时必填，FlowConfig JSON 文件路径；路径必须在会话工作目录内",
    )
    session_id: str = Field(min_length=1, description="会话 ID，用于隔离 Cookie、页面和并发锁")
    initial_vars: Dict[str, Any] = Field(default_factory=dict, description="run 时的初始变量，用于 URL/value 模板")
    resume_token: Optional[str] = Field(default=None, description="resume 时由 awaiting_agent 返回的 resume_token")
    resume_data: Dict[str, Any] = Field(default_factory=dict, description="resume 时外部 Agent 回传的数据")
    clear_memory_on_finish: bool = Field(default=True, description="终态时是否清理进程内会话状态")
    purge_persisted_cookies: bool = Field(default=False, description="清理会话时是否同时删除磁盘上的 Cookie/localStorage")
    headless: bool = Field(default=True, description="首次创建浏览器会话时是否无头；切换模式前请先执行 close")
    include_challenge_screenshot_base64: bool = Field(default=False, description="遇到人机验证时是否在结果中返回截图 base64")

    def load_flow(self, context: ToolContext) -> FlowConfig:
        if not self.flow:
            raise ToolExecutionError("run/resume 操作必须提供 flow 文件路径")
        try:
            return load_flow_config(context.path("flow"))
        except (OSError, ValueError) as exc:
            raise ToolExecutionError(str(exc)) from exc


class WebAutoFlowResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: Optional[str] = None
    flow_name: Optional[str] = None
    version: Optional[str] = None
    session_id: Optional[str] = None
    resume_token: Optional[str] = None
    node_id: Optional[str] = None
    node_name: Optional[str] = None
    url: Optional[str] = None
    extract_prompt: Optional[str] = None
    stopped_at_node: Optional[str] = None
    error: Optional[str] = None
    reason: Optional[str] = None
    vars: Dict[str, Any] = Field(default_factory=dict)
    history: List[Dict[str, Any]] = Field(default_factory=list)
    extracted: Dict[str, Any] = Field(default_factory=dict)


class WebAutoFlowTool(ABSTool[WebAutoFlowParameters, WebAutoFlowResult]):
    tool_name = "web_auto_flow"
    description = "执行 Web 自动化 FlowConfig：支持顺序节点、表单填充、规则提取、点击等待接口、Cookie/localStorage 持久化，以及 awaiting_agent 续跑"
    request_model = WebAutoFlowParameters
    requires_approval = True
    uses_sandbox = True
    summary_fields = ("action", "session_id")

    def path_arguments(self, request: WebAutoFlowParameters) -> dict[str, PathArgument]:
        if request.flow is None or request.action not in {"run", "resume"}:
            return {}
        return {
            "flow": PathArgument(
                request.flow,
                PathPermission.READ,
                allow_missing=False,
            ),
        }

    async def execute(
        self,
        session_id: str,
        context: ToolContext,
        request: WebAutoFlowParameters,
    ) -> WebAutoFlowResult:
        try:
            if request.action == "close":
                await _close_flow_engine()
                return WebAutoFlowResult(status="closed", session_id=request.session_id)

            if request.action == "clear_session":
                if _FLOW_ENGINE is None:
                    return WebAutoFlowResult(
                        status="cleared",
                        session_id=request.session_id,
                        cleared_checkpoints=0,
                        cleared_store_cache=False,
                        purged_persisted_cookies=False,
                    )
                result = await _FLOW_ENGINE.clear_session_memory(
                    request.session_id,
                    purge_persisted_cookies=request.purge_persisted_cookies,
                )
                return WebAutoFlowResult(**result)

            flow = request.load_flow(context)
            raw_storage_dir = Path(flow.session_persistence.storage_dir).expanduser()
            storage_dir = raw_storage_dir if raw_storage_dir.is_absolute() else context.workspaces[0] / raw_storage_dir
            storage_dir = storage_dir.resolve()
            # if not any(storage_dir.is_relative_to(workspace.resolve()) for workspace in context.workspaces):
            #     raise ToolExecutionError("flow.session_persistence.storage_dir 必须位于会话工作目录内")
            flow.session_persistence.storage_dir = str(storage_dir)

            engine = _get_flow_engine(request.headless)
            screenshot_dir = str(context.workspaces[0] / "challenge_screenshots")

            if request.action == "resume":
                if not request.resume_token:
                    raise ToolExecutionError("resume 操作必须提供 resume_token")
                resume = AgentResumePayload(
                    resume_token=request.resume_token,
                    data=request.resume_data,
                )
                result = await engine.execute(
                    flow=flow,
                    session_id=request.session_id,
                    resume=resume,
                    clear_memory_on_finish=request.clear_memory_on_finish,
                    purge_persisted_cookies=request.purge_persisted_cookies,
                    challenge_screenshot_dir=screenshot_dir,
                    include_challenge_screenshot_base64=request.include_challenge_screenshot_base64,
                )
                return WebAutoFlowResult(**result)

            result = await engine.execute(
                flow=flow,
                session_id=request.session_id,
                initial_vars=request.initial_vars,
                clear_memory_on_finish=request.clear_memory_on_finish,
                purge_persisted_cookies=request.purge_persisted_cookies,
                challenge_screenshot_dir=screenshot_dir,
                include_challenge_screenshot_base64=request.include_challenge_screenshot_base64,
            )
            return WebAutoFlowResult(**result)
        except ToolExecutionError:
            raise
        except ImportError as exc:
            raise ToolExecutionError(
                "Playwright 未安装，请安装 playwright 并执行 playwright install chromium",
            ) from exc
        except Exception as exc:
            raise ToolExecutionError(f"Web 自动化流程执行失败：{exc}") from exc
