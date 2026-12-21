from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock

import pytest

import loong_local.tools.web_auto.playwright_browser as pw_mod

from loong_local.tools.web_auto.auto_model import CookieRecord, FieldRule
from loong_local.tools.web_auto.playwright_browser import PlaywrightBrowserSession


@dataclass
class _FakeLocator:
    count_value: int = 1
    text_value: str = "  Hello World  "
    html_value: str = "<span>Hello</span>"
    input_value_str: str = "ORD-100"
    attr_map: Dict[str, str] | None = None

    async def count(self) -> int:
        return self.count_value

    async def inner_text(self) -> str:
        return self.text_value

    async def inner_html(self) -> str:
        return self.html_value

    async def input_value(self) -> str:
        return self.input_value_str

    async def get_attribute(self, name: str) -> str | None:
        if not self.attr_map:
            return None
        return self.attr_map.get(name)


class _FakePage:
    def __init__(self, initial_url: str = "about:blank", locators: Dict[str, _FakeLocator] | None = None) -> None:
        self.url = initial_url
        self._locators = locators or {}
        self.goto_calls: List[tuple[str, Dict[str, Any]]] = []

    async def goto(self, url: str, **kwargs: Any) -> None:
        self.url = url
        self.goto_calls.append((url, kwargs))

    def locator(self, selector: str) -> MagicMock:
        target = self._locators.get(selector, _FakeLocator(count_value=0))
        mock_locator = MagicMock()
        mock_locator.first = target
        return mock_locator


class _FakeContext:
    def __init__(self, page: _FakePage | None = None) -> None:
        self.page = page or _FakePage()
        self.timeout_ms: int | None = None
        self.added_cookies: List[List[Dict[str, Any]]] = []
        self._cookies: List[Dict[str, Any]] = []
        self.close = AsyncMock()

    def set_default_timeout(self, timeout_ms: int) -> None:
        self.timeout_ms = timeout_ms

    async def new_page(self) -> _FakePage:
        return self.page

    async def add_cookies(self, cookies: List[Dict[str, Any]]) -> None:
        self.added_cookies.append(list(cookies))
        cookie_map = {
            (c.get("domain", ""), c.get("path", "/"), c["name"]): c
            for c in self._cookies
        }
        for c in cookies:
            cookie_map[(c.get("domain", ""), c.get("path", "/"), c["name"])] = c
        self._cookies = list(cookie_map.values())

    async def cookies(self) -> List[Dict[str, Any]]:
        return list(self._cookies)


class _FakeBrowser:
    def __init__(self, context: _FakeContext | None = None) -> None:
        self.context = context or _FakeContext()
        self.launch_contexts = 0
        self.close = AsyncMock()

    async def new_context(self, **kwargs: Any) -> _FakeContext:
        self.launch_contexts += 1
        return self.context


def _install_playwright_mocks(
    monkeypatch: pytest.MonkeyPatch,
    fake_browser: _FakeBrowser,
) -> tuple[AsyncMock, AsyncMock, AsyncMock]:
    stop_mock = AsyncMock()
    launch_mock = AsyncMock(return_value=fake_browser)

    chromium_mock = MagicMock()
    chromium_mock.launch = launch_mock

    pw_instance = MagicMock()
    pw_instance.chromium = chromium_mock
    pw_instance.stop = stop_mock

    start_mock = AsyncMock(return_value=pw_instance)
    starter = MagicMock()
    starter.start = start_mock

    monkeypatch.setattr(pw_mod, "async_playwright", lambda: starter)
    return start_mock, launch_mock, stop_mock


async def test_start_and_close_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证 start 幂等性与 close 完整释放槽位、浏览器和 Playwright"""
    fake_context = _FakeContext()
    fake_browser = _FakeBrowser(context=fake_context)
    start_mock, launch_mock, stop_mock = _install_playwright_mocks(monkeypatch, fake_browser)

    session = PlaywrightBrowserSession(headless=True, channel="chromium")
    await session.start()
    await session.start()

    assert start_mock.await_count == 1
    assert launch_mock.await_count == 1

    await session.navigate("ops:slot_1", "https://example.internal/home")
    await session.close()

    fake_context.close.assert_awaited_once()
    fake_browser.close.assert_awaited_once()
    stop_mock.assert_awaited_once()
    assert session._slots == {}


async def test_navigate_skips_duplicate_url_and_clear_memory_keeps_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证首次导航、同 URL 跳过 goto，以及 clear_memory_session 仅摘除槽位不关上下文"""
    fake_context = _FakeContext()
    fake_browser = _FakeBrowser(context=fake_context)
    _install_playwright_mocks(monkeypatch, fake_browser)

    session = PlaywrightBrowserSession(headless=True)
    sid = "ops:nav_slot"

    await session.navigate(sid, "https://example.internal/orders/1")
    await session.navigate(sid, "https://example.internal/orders/1")
    await session.navigate(sid, "https://example.internal/orders/2")

    assert [c[0] for c in fake_context.page.goto_calls] == [
        "https://example.internal/orders/1",
        "https://example.internal/orders/2",
    ]
    assert fake_browser.launch_contexts == 1

    await session.clear_memory_session(sid)
    fake_context.close.assert_not_awaited()
    assert sid not in session._slots


async def test_load_and_dump_cookies(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证 Cookie 过滤注入与 dump_cookies 归一化"""
    fake_context = _FakeContext()
    fake_context._cookies = [
        {"name": "sid", "value": "s_val", "domain": "example.internal", "path": "/", "expires": -1, "httpOnly": True},
        {"name": "exp", "value": "e_val", "domain": "example.internal", "path": "/app", "expires": 1800000000.0, "httpOnly": False},
    ]
    fake_browser = _FakeBrowser(context=fake_context)
    _install_playwright_mocks(monkeypatch, fake_browser)

    session = PlaywrightBrowserSession(headless=True)
    sid = "ops:cookie_slot"

    await session.load_cookies(sid, [])
    assert fake_context.added_cookies == []

    await session.load_cookies(
        sid,
        [
            CookieRecord(name="sid", value="s_val", domain="example.internal", path="/", http_only=True),
            CookieRecord(name="invalid_no_domain", value="x", domain=""),
        ],
    )
    assert len(fake_context.added_cookies) == 1
    assert len(fake_context.added_cookies[0]) == 1
    assert fake_context.added_cookies[0][0]["httpOnly"] is True

    dumped = await session.dump_cookies(sid)
    assert len(dumped) == 2
    assert dumped[0].expires is None
    assert dumped[1].expires == 1800000000.0


async def test_extract_by_rules_fallback_attrs_transforms_and_required(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证多选择器降级、text/html/value/自定义属性、清洗转换与 required 校验"""
    locators = {
        "#missing": _FakeLocator(count_value=0),
        ".title": _FakeLocator(count_value=1, text_value="  Order Title  "),
        ".body": _FakeLocator(count_value=1, html_value="<b>Bold</b>"),
        "#code": _FakeLocator(count_value=1, input_value_str="  ABC-9  "),
        "[data-tag]": _FakeLocator(count_value=1, attr_map={"data-tag": "VIP"}),
    }
    fake_page = _FakePage(locators=locators)
    fake_context = _FakeContext(page=fake_page)
    fake_browser = _FakeBrowser(context=fake_context)
    _install_playwright_mocks(monkeypatch, fake_browser)

    session = PlaywrightBrowserSession(headless=True)
    sid = "ops:extract_slot"

    rules = {
        "title": FieldRule(selectors=["#missing", ".title"], attr="text", transform="trim", required=True),
        "body": FieldRule(selectors=[".body"], attr="html", required=True),
        "code": FieldRule(selectors=["#code"], attr="value", transform="lower", required=True),
        "tag": FieldRule(selectors=["[data-tag]"], attr="data-tag", transform="lower", required=True),
        "optional_note": FieldRule(selectors=["#missing"], attr="text", required=False),
    }

    extracted = await session.extract_by_rules(sid, rules, state_vars={})
    assert extracted == {
        "title": "Order Title",
        "body": "<b>Bold</b>",
        "code": "  abc-9  ",
        "tag": "vip",
        "optional_note": None,
    }

    with pytest.raises(RuntimeError, match="rule_extract_failed:must_exist"):
        await session.extract_by_rules(
            sid,
            {"must_exist": FieldRule(selectors=["#missing"], attr="text", required=True)},
            state_vars={},
        )
