"""Playwright 浏览器操作工具。

通过页面交互验证 Web 功能；浏览器会话按 ``session_id`` 在工具实例之间复用，
使用显式的 ``close`` 操作释放资源。
"""

from __future__ import annotations

from typing import Literal, Any

from pydantic import BaseModel, ConfigDict, Field

from loong_local.tools.base_tool import (
    ABSTool,
    BaseToolParameters,
    PathArgument,
    ToolContext,
    ToolExecutionError,
)
from loong_local.tools.browser.browser_session import close_browser, ensure_page
from loong_local.tools.security import PathPermission
from loong_local.tools.tool_schema import build_parameters_schema_from_model


class PlaywrightParameters(BaseToolParameters):
    model_config = ConfigDict(extra="forbid")

    action: Literal["open", "click", "fill", "text", "screenshot", "close"] = Field(
        description=(
            "open=打开 URL；click=点击元素；fill=输入文本；"
            "text=读取页面文本；screenshot=截图；close=关闭当前会话浏览器"
        ),
    )
    url: str | None = Field(default=None, description="action=open 时必填的目标 URL")
    selector: str | None = Field(default=None, description="CSS 选择器（click/fill 必填，text 可选）")
    value: str | None = Field(default=None, description="action=fill 时输入的文本")
    path: str = Field(
        default="playwright-screenshot.png",
        description="action=screenshot 时保存到工作区内的相对路径或绝对路径",
    )
    headless: bool | None = Field(
        default=None,
        description="首次启动浏览器时是否无头；true 无头，false 有头，null 沿用当前或默认无头",
    )
    restart: bool = Field(
        default=False,
        description="为 true 时强制重启当前会话的浏览器（常用于切换有头/无头模式）",
    )
    full_page: bool = Field(default=False, description="action=screenshot 时是否截取完整页面")
    timeout: float = Field(
        default=30.0,
        gt=0,
        le=120.0,
        description="操作超时时间（秒，大于 0 且不超过 120）",
    )


class PlaywrightResult(BaseModel):
    action: str
    url: str | None = None
    title: str | None = None
    content: str | None = None
    path: str | None = None


class PlaywrightTool(ABSTool[PlaywrightParameters, PlaywrightResult]):
    tool_name = "playwright"
    request_model = PlaywrightParameters
    requires_approval = True
    uses_sandbox = True
    summary_fields = ("action", "url", "selector")

    @classmethod
    def description(cls, provider: str | None = None) -> str:
        """按模型厂商返回工具描述与调用示例；未匹配时默认使用 openai。"""
        base = (
            "使用浏览器打开网页（action='open'）、点击元素（action='click'）、"
            "填写输入框（action='fill'）、读取文本（action='text'）、"
            "截图（action='screenshot'）或关闭当前会话浏览器（action='close'）。"
            "同一会话内共享浏览器上下文；传入 restart=true 可切换有头/无头模式。"
        )
        examples = (
            "Examples:\n"
            "- Open page: "
            '{"action":"open","url":"https://example.com","headless":false}\n'
            "- Fill & click: "
            '{"action":"fill","selector":"#kw","value":"playwright"}\n'
            "- Read text: "
            '{"action":"text","selector":"main"}\n'
            "- Screenshot: "
            '{"action":"screenshot","path":"page.png","full_page":true}\n'
            "- Close session: "
            '{"action":"close"}'
        )

        normalized = (provider or "").strip().lower()
        if normalized in {"anthropic", "claude"}:
            return (
                f"{base}\n"
                "<usage>\n"
                "- 优先复用当前会话完成多步交互；切换有头/无头时显式传 restart=true。\n"
                "- 操作完成后调用 action='close' 释放浏览器资源。\n"
                "</usage>\n"
                f"{examples}"
            )

        return (
            f"{base} "
            "参数约束：open 需传 url；click/fill 需传 selector；"
            "action='close' 时无需传其他业务字段。\n"
            f"{examples}"
        )


    @classmethod
    def build_parameters_schema(cls, provider: str | None = None) -> dict[str, Any]:
        """按模型厂商（provider）生成参数 JSON Schema；默认走 request_model，可由子类覆写。"""
        return build_parameters_schema_from_model( cls.request_model, provider)

    def path_arguments(self, request: PlaywrightParameters) -> dict[str, PathArgument]:
        if request.action != "screenshot":
            return {}
        return {
            "path": PathArgument(
                request.path,
                PathPermission.WRITE,
                allow_missing=True,
            ),
        }

    async def execute(
        self,
        session_id: str,
        context: ToolContext,
        request: PlaywrightParameters,
    ) -> PlaywrightResult:
        if request.action == "close":
            try:
                await close_browser(session_id=session_id)
                return PlaywrightResult(action="close", content="浏览器会话已关闭")
            except Exception as exc:
                raise ToolExecutionError(f"关闭浏览器失败：{exc}") from exc

        try:
            page = await ensure_page(
                request.headless,
                session_id=session_id,
                restart=request.restart,
            )
        except ImportError as exc:
            raise ToolExecutionError(
                "Playwright 未安装，请安装 playwright 并执行 playwright install chromium",
            ) from exc
        except Exception as exc:
            raise ToolExecutionError(f"启动 Playwright 浏览器失败：{exc}") from exc

        timeout_ms = request.timeout * 1000
        try:
            if request.action == "open":
                if not request.url:
                    raise ToolExecutionError("open 操作必须提供 url")
                await page.goto(request.url, wait_until="domcontentloaded", timeout=timeout_ms)
            elif request.action == "click":
                if not request.selector:
                    raise ToolExecutionError("click 操作必须提供 selector")
                await page.click(request.selector, timeout=timeout_ms)
            elif request.action == "fill":
                if not request.selector or request.value is None:
                    raise ToolExecutionError("fill 操作必须提供 selector 和 value")
                await page.fill(request.selector, request.value, timeout=timeout_ms)
            elif request.action == "text":
                target_selector = request.selector or "body"
                content = await page.inner_text(target_selector, timeout=timeout_ms)
                return PlaywrightResult(
                    action="text",
                    url=page.url,
                    title=await page.title(),
                    content=content,
                )
            elif request.action == "screenshot":
                target = context.path("path")
                await page.screenshot(
                    path=str(target),
                    full_page=request.full_page,
                    timeout=timeout_ms,
                )
                return PlaywrightResult(
                    action="screenshot",
                    url=page.url,
                    title=await page.title(),
                    path=context.display_path(target),
                )
            else:
                raise ToolExecutionError(f"不支持的 Playwright 操作：{request.action}")

            return PlaywrightResult(
                action=request.action,
                url=page.url,
                title=await page.title(),
            )
        except ToolExecutionError:
            raise
        except Exception as exc:
            raise ToolExecutionError(f"Playwright 操作失败：{exc}") from exc
