"""Playwright 按 session_id 共享浏览器会话与 XHR/fetch 响应捕获。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

DEFAULT_SESSION_ID = "default"
MAX_CAPTURE_COUNT = 100
MAX_CAPTURE_BODY = 200_000


class CapturedRequest(BaseModel):
    url: str
    method: str
    status: int
    resource_type: str
    content_type: str = ""
    request_body: str | None = None
    body: str | None = None


@dataclass
class BrowserSessionEntry:
    session_id: str
    playwright: Any = None
    browser: Any = None
    page: Any = None
    headless: bool | None = None
    loop: asyncio.AbstractEventLoop | None = None
    captures: list[CapturedRequest] = field(default_factory=list)
    capture_tasks: set[asyncio.Task[Any]] = field(default_factory=set)


_sessions: dict[str, BrowserSessionEntry] = {}
_registry_lock = asyncio.Lock()


def _normalize_session_id(session_id: str | None) -> str:
    sid = (session_id or "").strip()
    return sid or DEFAULT_SESSION_ID


def _make_response_handler(entry: BrowserSessionEntry):
    def _on_response(response: Any) -> None:
        if response.request.resource_type not in {"xhr", "fetch"}:
            return
        if entry.page is None or entry.page.is_closed():
            return
        task = asyncio.create_task(_capture_response(entry, response))
        entry.capture_tasks.add(task)
        task.add_done_callback(entry.capture_tasks.discard)

    return _on_response


async def _capture_response(entry: BrowserSessionEntry, response: Any) -> None:
    try:
        content_type = (response.headers.get("content-type") or "").lower()
        body = None
        if any(value in content_type for value in ("json", "text", "xml", "javascript")):
            with suppress(Exception):
                body = (await response.text())[:MAX_CAPTURE_BODY]

        request = response.request
        request_body = request.post_data
        if request_body is not None:
            request_body = request_body[:MAX_CAPTURE_BODY]

        entry.captures.append(
            CapturedRequest(
                url=response.url,
                method=request.method,
                status=response.status,
                resource_type=request.resource_type,
                content_type=content_type,
                request_body=request_body,
                body=body,
            )
        )
        if len(entry.captures) > MAX_CAPTURE_COUNT:
            del entry.captures[: len(entry.captures) - MAX_CAPTURE_COUNT]
    except Exception:
        pass


async def _drain_capture_tasks(entry: BrowserSessionEntry, timeout: float = 1.0) -> None:
    if not entry.capture_tasks:
        return
    pending = list(entry.capture_tasks)
    for task in pending:
        if not task.done():
            task.cancel()
    with suppress(asyncio.TimeoutError, Exception):
        await asyncio.wait_for(
            asyncio.gather(*pending, return_exceptions=True),
            timeout=timeout,
        )
    entry.capture_tasks.clear()


async def _teardown_entry(entry: BrowserSessionEntry) -> None:
    await _drain_capture_tasks(entry)

    page = entry.page
    browser = entry.browser
    playwright = entry.playwright

    entry.page = None
    entry.browser = None
    entry.playwright = None
    entry.headless = None
    entry.loop = None
    entry.captures.clear()

    if page is not None:
        with suppress(Exception):
            await page.close()
    if browser is not None:
        with suppress(Exception):
            await browser.close()
    if playwright is not None:
        with suppress(Exception):
            await playwright.stop()


async def ensure_page(
    headless: bool | None = None,
    *,
    session_id: str | None = None,
    restart: bool = False,
) -> Any:
    """按 session_id 获取或启动共享 Chromium 页面；断开、跨 loop 或 restart 时重建。"""
    from playwright.async_api import async_playwright

    sid = _normalize_session_id(session_id)
    current_loop = asyncio.get_running_loop()

    async with _registry_lock:
        entry = _sessions.get(sid)
        if entry is None:
            entry = BrowserSessionEntry(session_id=sid)
            _sessions[sid] = entry

        if entry.page is not None and not entry.page.is_closed():
            try:
                connected = (
                    entry.loop is current_loop
                    and entry.browser is not None
                    and entry.browser.is_connected()
                )
            except Exception:
                connected = False
            if connected and (not restart or headless is None or headless == entry.headless):
                return entry.page
            await _teardown_entry(entry)
        elif entry.browser is not None or entry.playwright is not None:
            await _teardown_entry(entry)

        effective_headless = (
            headless
            if headless is not None
            else (entry.headless if entry.headless is not None else True)
        )
        playwright = await async_playwright().start()
        try:
            browser = await playwright.chromium.launch(
                headless=effective_headless,
                args=["--disable-dev-shm-usage"],
            )
            page = await browser.new_page()
        except Exception:
            with suppress(Exception):
                await playwright.stop()
            raise

        entry.playwright = playwright
        entry.browser = browser
        entry.page = page
        entry.headless = effective_headless
        entry.loop = current_loop
        entry.captures.clear()
        page.on("response", _make_response_handler(entry))
        return page


async def close_browser(session_id: str | None = None) -> None:
    """关闭并清空指定 session_id 的共享浏览器会话；若 session_id 为 None 则清空全部。"""
    async with _registry_lock:
        if session_id is None:
            targets = list(_sessions.values())
            _sessions.clear()
        else:
            sid = _normalize_session_id(session_id)
            entry = _sessions.pop(sid, None)
            targets = [entry] if entry is not None else []

    for entry in targets:
        await _teardown_entry(entry)


@asynccontextmanager
async def browser_session(
    headless: bool | None = None,
    *,
    session_id: str | None = None,
    restart: bool = False,
) -> AsyncIterator[Any]:
    """单次自闭环脚本/测试用上下文管理器；退出时自动关闭并清空对应会话。"""
    sid = _normalize_session_id(session_id)
    try:
        page = await ensure_page(headless=headless, session_id=sid, restart=restart)
        yield page
    finally:
        await close_browser(session_id=sid)


def clear_captures(session_id: str | None = None) -> None:
    """仅清空指定会话（或全部会话）的捕获缓存，不关闭浏览器。"""
    if session_id is None:
        for entry in _sessions.values():
            entry.captures.clear()
        return
    entry = _sessions.get(_normalize_session_id(session_id))
    if entry is not None:
        entry.captures.clear()


def get_captures(session_id: str | None = None) -> list[CapturedRequest]:
    """读取指定会话的已捕获 XHR/fetch 记录。"""
    entry = _sessions.get(_normalize_session_id(session_id))
    return list(entry.captures) if entry is not None else []


def get_page(session_id: str | None = None) -> Any:
    """获取指定会话当前已激活的 Page（不存在或已关闭则返回 None）。"""
    entry = _sessions.get(_normalize_session_id(session_id))
    if entry is None or entry.page is None or entry.page.is_closed():
        return None
    return entry.page
