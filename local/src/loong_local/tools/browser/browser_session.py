"""Playwright 共享浏览器会话与 XHR/fetch 响应捕获。"""
import asyncio

from pydantic import BaseModel


class CapturedRequest(BaseModel):
    url: str
    method: str
    status: int
    resource_type: str
    content_type: str = ""
    request_body: str | None = None
    body: str | None = None


_browser = None
_page = None
_playwright = None
_headless: bool | None = None
_loop = None
_captures: list[CapturedRequest] = []
_capture_tasks: set[asyncio.Task] = set()
MAX_CAPTURE_COUNT = 100
MAX_CAPTURE_BODY = 200_000


def _on_response(response) -> None:
    if response.request.resource_type not in {"xhr", "fetch"}:
        return
    task = asyncio.create_task(_capture_response(response))
    _capture_tasks.add(task)
    task.add_done_callback(_capture_tasks.discard)


async def _capture_response(response) -> None:
    try:
        content_type = (response.headers.get("content-type") or "").lower()
        body = None
        if any(value in content_type for value in ("json", "text", "xml", "javascript")):
            try:
                body = (await response.text())[:MAX_CAPTURE_BODY]
            except Exception:
                body = None

        request = response.request
        request_body = request.post_data
        if request_body is not None:
            request_body = request_body[:MAX_CAPTURE_BODY]

        _captures.append(CapturedRequest(
            url=response.url,
            method=request.method,
            status=response.status,
            resource_type=request.resource_type,
            content_type=content_type,
            request_body=request_body,
            body=body,
        ))
        if len(_captures) > MAX_CAPTURE_COUNT:
            del _captures[:len(_captures) - MAX_CAPTURE_COUNT]
    except Exception:
        pass


async def ensure_page(headless: bool | None = None, *, restart: bool = False):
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
        await close_browser()

    effective_headless = headless if headless is not None else (_headless if _headless is not None else True)
    _playwright = await async_playwright().start()
    _browser = await _playwright.chromium.launch(
        headless=effective_headless,
        args=["--disable-dev-shm-usage"],
    )
    _page = await _browser.new_page()
    _page.on("response", _on_response)
    _captures.clear()
    _headless = effective_headless
    _loop = asyncio.get_running_loop()
    return _page


async def close_browser() -> None:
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
    _captures.clear()


def get_captures() -> list[CapturedRequest]:
    return list(_captures)
