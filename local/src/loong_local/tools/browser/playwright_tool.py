"""Playwright 浏览器操作工具。

通过 HTTP 页面交互验证 Web 功能；浏览器会话在工具实例之间复用，
使用显式的 ``close`` 操作释放资源。
"""
import asyncio
from typing import Literal
from pydantic import BaseModel, Field

from loong_local.tools.base_tool import (
    ABSTool,
    BaseToolParameters,
    PathArgument,
    ToolContext,
    ToolExecutionError,
)
from loong_local.tools.security import PathPermission


class PlaywrightParameters(BaseToolParameters):
    action: Literal["open", "click", "fill", "text", "screenshot", "close"] = Field(
        description="open=打开 URL，click=点击，fill=输入，text=读取文本，screenshot=截图，close=关闭浏览器",
    )
    url: str | None = Field(default=None, description="open 时访问的 URL")
    selector: str | None = Field(default=None, description="CSS 选择器")
    value: str | None = Field(default=None, description="fill 时输入的值")
    path: str = Field(
        default="playwright-screenshot.png",
        description="screenshot 时保存到工作区内的相对路径或绝对路径",
    )
    headless: bool | None = Field(
        default=None,
        description="open 时是否使用无头浏览器：true 无头，false 有头；不传沿用当前浏览器，首次默认无头",
    )
    full_page: bool = Field(default=False, description="screenshot 是否截取完整页面")
    timeout: float = Field(default=30, gt=0, le=120, description="操作超时时间（秒）")


class PlaywrightResult(BaseModel):
    action: str
    url: str | None = None
    title: str | None = None
    content: str | None = None
    path: str | None = None


_browser = None
_page = None
_playwright = None
_headless: bool | None = None
_loop = None


async def _ensure_page(headless: bool | None = None, *, restart: bool = False):
    """延迟启动 Chromium；打开指定有头/无头模式时可切换浏览器实例。"""
    global _browser, _page, _playwright, _headless, _loop
    from playwright.async_api import async_playwright

    if _page is not None and not _page.is_closed():
        try:
            connected = (
                _loop is asyncio.get_running_loop()
                and _browser is not None
                and _browser.is_connected()
            )
        except Exception:
            connected = False
        if connected:
            if not restart or headless is None or headless == _headless:
                return _page
        await _close_browser()

    effective_headless = headless if headless is not None else (_headless if _headless is not None else True)
    _playwright = await async_playwright().start()
    _browser = await _playwright.chromium.launch(
        headless=effective_headless,
        args=["--disable-dev-shm-usage"],
    )
    _page = await _browser.new_page()
    _headless = effective_headless
    _loop = asyncio.get_running_loop()
    return _page


async def _close_browser() -> None:
    global _browser, _page, _playwright, _headless, _loop
    if _browser is not None:
        try:
            await _browser.close()
        except Exception:
            pass
    if _playwright is not None:
        try:
            await _playwright.stop()
        except Exception:
            pass
    _browser = None
    _page = None
    _playwright = None
    _headless = None
    _loop = None


class PlaywrightTool(ABSTool[PlaywrightParameters, PlaywrightResult]):
    tool_name = "playwright"
    description = "使用无头浏览器打开网页、点击元素、填写输入框、读取页面文本或截图"
    request_model = PlaywrightParameters
    requires_approval = True
    uses_sandbox = True
    summary_fields = ("action", "url", "selector")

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

    async def execute(self, context: ToolContext, request: PlaywrightParameters) -> PlaywrightResult:
        if request.action == "close":
            await _close_browser()
            return PlaywrightResult(action="close")

        try:
            page = await _ensure_page(request.headless, restart=request.action == "open")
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
                if request.selector:
                    content = await page.inner_text(request.selector, timeout=timeout_ms)
                else:
                    content = await page.inner_text("body", timeout=timeout_ms)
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
