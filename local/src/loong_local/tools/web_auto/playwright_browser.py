from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright, \
    Response

from loong_local.tools.web_auto.auto_model import CookieRecord, FieldRule, FillRule, \
    BrowserSessionPort, ClickActionRule


class _StrictVarDict(dict):
    def __missing__(self, key: str) -> str:
        raise ValueError(f"missing_fill_var:{key}")


@dataclass
class BrowserSlot:
    session_id: str
    context: BrowserContext
    page: Page


class PlaywrightBrowserSession(BrowserSessionPort):
    """实现 BrowserSessionPort 的常驻 Playwright 槽位管理器"""

    def __init__(
        self,
        *,
        headless: bool = False,
        channel: Optional[str] = "chromium",
        viewport: Optional[Dict[str, int]] = None,
        default_timeout_ms: int = 15000,
    ) -> None:
        self._headless = headless
        self._channel = channel
        self._viewport = viewport or {"width": 1280, "height": 800}
        self._default_timeout_ms = default_timeout_ms

        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._slots: Dict[str, BrowserSlot] = {}
        self._init_lock = asyncio.Lock()

    async def start(self) -> None:
        async with self._init_lock:
            if self._browser is not None:
                return
            self._playwright = await async_playwright().start()
            launch_kwargs: Dict[str, Any] = {"headless": self._headless}
            if self._channel:
                launch_kwargs["channel"] = self._channel
            self._browser = await self._playwright.chromium.launch(**launch_kwargs)

    async def close(self) -> None:
        for slot in list(self._slots.values()):
            await slot.context.close()
        self._slots.clear()
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None

    async def _get_or_create_slot(self, session_id: str) -> BrowserSlot:
        if self._browser is None:
            await self.start()
        assert self._browser is not None

        slot = self._slots.get(session_id)
        if slot is None:
            context = await self._browser.new_context(viewport=self._viewport)
            context.set_default_timeout(self._default_timeout_ms)
            page = await context.new_page()
            slot = BrowserSlot(session_id=session_id, context=context, page=page)
            self._slots[session_id] = slot
        return slot

    async def navigate(self, session_id: str, url: str) -> None:
        slot = await self._get_or_create_slot(session_id)
        if slot.page.url != url:
            await slot.page.goto(url, wait_until="domcontentloaded")

    async def load_cookies(self, session_id: str, cookies: List[CookieRecord]) -> None:
        if not cookies:
            return
        slot = await self._get_or_create_slot(session_id)
        pw_cookies = [
            {
                "name": c.name,
                "value": c.value,
                "domain": c.domain,
                "path": c.path or "/",
                **({"expires": float(c.expires)} if c.expires is not None else {}),
                "httpOnly": bool(c.http_only),
            }
            for c in cookies
            if c.domain and c.name
        ]
        if pw_cookies:
            await slot.context.add_cookies(pw_cookies)

    async def dump_cookies(self, session_id: str) -> List[CookieRecord]:
        slot = await self._get_or_create_slot(session_id)
        raw_cookies = await slot.context.cookies()
        return [
            CookieRecord(
                name=c["name"],
                value=c["value"],
                domain=c.get("domain", ""),
                path=c.get("path", "/"),
                expires=c.get("expires") if (c.get("expires", -1) or -1) > 0 else None,
                http_only=bool(c.get("httpOnly", False)),
            )
            for c in raw_cookies
        ]

    @staticmethod
    def _apply_transform(value: Optional[str], transform: Optional[str]) -> Optional[str]:
        if value is None or not transform:
            return value
        if transform == "trim":
            return value.strip()
        if transform == "lower":
            return value.lower()
        if transform == "upper":
            return value.upper()
        return value

    async def extract_by_rules(
        self, session_id: str, rules: Dict[str, FieldRule], state_vars: Dict[str, Any]
    ) -> Dict[str, Any]:
        slot = await self._get_or_create_slot(session_id)
        page = slot.page
        result: Dict[str, Any] = {}

        for field_name, rule in rules.items():
            matched_value: Optional[str] = None
            for selector in rule.selectors:
                locator = page.locator(selector).first
                if await locator.count() == 0:
                    continue
                if rule.attr == "text":
                    matched_value = await locator.inner_text()
                elif rule.attr == "html":
                    matched_value = await locator.inner_html()
                elif rule.attr == "value":
                    matched_value = await locator.input_value()
                else:
                    matched_value = await locator.get_attribute(rule.attr)
                if matched_value is not None:
                    break

            if matched_value is None and rule.required:
                raise RuntimeError(f"rule_extract_failed:{field_name}:selectors={rule.selectors}")

            result[field_name] = self._apply_transform(matched_value, rule.transform)

        return result

    async def fill_by_rules(
        self, session_id: str, rules: Dict[str, FillRule], state_vars: Dict[str, Any]
    ) -> Dict[str, Any]:
        slot = await self._get_or_create_slot(session_id)
        page = slot.page
        summary: Dict[str, Any] = {}

        for field_name, rule in rules.items():
            rendered_value = rule.value.format_map(_StrictVarDict(state_vars))
            matched = False

            for selector in rule.selectors:
                locator = page.locator(selector).first
                if await locator.count() == 0:
                    continue
                if rule.clear_first:
                    await locator.fill("")
                await locator.fill(rendered_value)
                matched = True
                break

            if not matched:
                if rule.required:
                    raise RuntimeError(f"rule_fill_failed:{field_name}:selectors={rule.selectors}")
                summary[field_name] = {"filled": False, "secret": rule.secret}
                continue

            summary[field_name] = {
                "filled": True,
                "secret": rule.secret,
                "value": "***" if rule.secret else rendered_value,
            }

        return summary

    async def clear_memory_session(self, session_id: str) -> None:
        self._slots.pop(session_id, None)

    async def click_and_expect_response(
        self, session_id: str, rule: ClickActionRule, state_vars: Dict[str, Any]
    ) -> Dict[str, Any]:
        slot = await self._get_or_create_slot(session_id)
        page = slot.page

        target_locator = None
        for selector in rule.selectors:
            locator = page.locator(selector).first
            if await locator.count() > 0:
                target_locator = locator
                break

        if target_locator is None:
            if rule.required:
                raise RuntimeError(f"rule_click_failed:selectors={rule.selectors}")
            return {"clicked": False, "matched_response": None}

        rendered_pattern = (
            rule.url_pattern.format_map(_StrictVarDict(state_vars))
            if rule.url_pattern
            else None
        )
        expected_method = rule.method.upper() if rule.method else None

        def _predicate(resp: Response) -> bool:
            if expected_method and resp.request.method.upper() != expected_method:
                return False
            if not rendered_pattern:
                return True
            if rendered_pattern.startswith("^") or ".*" in rendered_pattern:
                return re.search(rendered_pattern, resp.url) is not None
            return rendered_pattern in resp.url

        async with page.expect_response(_predicate, timeout=rule.timeout_ms) as resp_info:
            await target_locator.click()

        response = await resp_info.value
        raw_text = await response.text()

        parsed_body: Any = raw_text
        if rule.parse_json:
            try:
                parsed_body = json.loads(raw_text)
            except json.JSONDecodeError:
                parsed_body = raw_text

        return {
            "clicked": True,
            "url": response.url,
            "status": response.status,
            "ok": response.ok,
            "body": parsed_body,
        }
