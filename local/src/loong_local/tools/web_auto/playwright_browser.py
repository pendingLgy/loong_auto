from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set
from weakref import WeakSet

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    Response,
    async_playwright,
)

from loong_contracts.utils.ant_url import CompiledUrlMatcher
from loong_local.tools.web_auto.auto_model import (
    BrowserSessionPort,
    ClickActionRule,
    CookieRecord,
    FieldRule,
    FillRule,
)
from loong_local.tools.web_auto.challege_guard.integration import (
    HumanChallengeDetectedError,
    PlaywrightChallengeMonitor,
)
from loong_local.tools.web_auto.challege_guard.plugins.amazon_checkpoint import (
    AmazonCheckpointPlugin,
)
from loong_local.tools.web_auto.challege_guard.plugins.common_waf import CommonWafDetectorPlugin
from loong_local.tools.web_auto.challege_guard.registry import ChallengeDetectorRegistry


class _StrictVarDict(dict):
    def __missing__(self, key: str) -> str:
        raise ValueError(f"missing_fill_var:{key}")


@dataclass
class BrowserSlot:
    session_id: str
    context: BrowserContext
    page: Page


def _build_default_challenge_registry() -> ChallengeDetectorRegistry:
    return ChallengeDetectorRegistry([
        AmazonCheckpointPlugin(),
        CommonWafDetectorPlugin(),
    ])


class PlaywrightBrowserSession(BrowserSessionPort):
    """显式实现 BrowserSessionPort 的常驻 Playwright 槽位管理器"""

    def __init__(
        self,
        *,
        headless: bool = False,
        channel: Optional[str] = "chromium",
        viewport: Optional[Dict[str, int]] = None,
        default_timeout_ms: int = 15000,
        storage_dir: Optional[str] = None,
        storage_ttl_seconds: int = 3600,
        atomic_write: bool = True,
        challenge_registry: Optional[ChallengeDetectorRegistry] = None,
        challenge_threshold: int = 60,
    ) -> None:
        self._headless = headless
        self._channel = channel
        self._viewport = viewport or {"width": 1280, "height": 800}
        self._default_timeout_ms = default_timeout_ms
        self._storage_dir = Path(storage_dir) if storage_dir else None
        self._storage_ttl_seconds = storage_ttl_seconds
        self._atomic_write = atomic_write

        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._slots: Dict[str, BrowserSlot] = {}
        self._init_lock = asyncio.Lock()
        self._storage_locks: Dict[str, asyncio.Lock] = {}

        self._challenge_registry: ChallengeDetectorRegistry = (
            challenge_registry or _build_default_challenge_registry()
        )
        self._challenge_threshold: int = challenge_threshold
        self._slot_monitors: Dict[str, PlaywrightChallengeMonitor] = {}
        self._bound_pages: WeakSet[Page] = WeakSet()

    def _get_or_create_monitor(self, session_id: str, slot: BrowserSlot) -> PlaywrightChallengeMonitor:
        monitor = self._slot_monitors.get(session_id)
        if monitor is None:
            monitor = PlaywrightChallengeMonitor(self._challenge_registry)
            self._slot_monitors[session_id] = monitor
        if slot.page not in self._bound_pages:
            monitor.bind(slot.page)
            self._bound_pages.add(slot.page)
        return monitor

    async def check_challenge(
        self, session_id: str, *, threshold: Optional[int] = None
    ) -> Any:
        slot = self._slots.get(session_id)
        if slot is None:
            return None
        monitor = self._get_or_create_monitor(session_id, slot)
        return await monitor.check(
            slot.page,
            threshold=threshold if threshold is not None else self._challenge_threshold,
        )

    def clear_challenge_signals(self, session_id: Optional[str] = None) -> None:
        if session_id is None:
            for monitor in self._slot_monitors.values():
                monitor.clear()
            return
        monitor = self._slot_monitors.get(session_id)
        if monitor is not None:
            monitor.clear()

    async def _guard_challenge(
        self, session_id: str, stage: str, *, threshold: Optional[int] = None
    ) -> None:
        result = await self.check_challenge(session_id, threshold=threshold)
        if result is not None and result.detected:
            raise HumanChallengeDetectedError(f"{session_id}:{stage}", result)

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
        for monitor in self._slot_monitors.values():
            monitor.clear()
        self._slot_monitors.clear()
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
        self._get_or_create_monitor(session_id, slot)
        return slot

    def _storage_lock(self, session_id: str) -> asyncio.Lock:
        if session_id not in self._storage_locks:
            self._storage_locks[session_id] = asyncio.Lock()
        return self._storage_locks[session_id]

    def _local_storage_path(self, session_id: str) -> Path:
        assert self._storage_dir is not None
        safe_id = session_id.replace(":", "_").replace("/", "_")
        return self._storage_dir / safe_id / "local_storage.json"

    async def navigate(self, session_id: str, url: str) -> None:
        slot = await self._get_or_create_slot(session_id)
        await self._guard_challenge(session_id, "navigate:pre")
        if slot.page.url != url:
            await slot.page.goto(url, wait_until="domcontentloaded")
        await self._guard_challenge(session_id, "navigate:post")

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

    async def dump_local_storage(
        self,
        session_id: str,
        keys: Optional[Sequence[str]] = None,
        *,
        persist: bool = False,
    ) -> Dict[str, Any]:
        """从当前槽位页面导出指定 key 的 localStorage（按 origin 分组）；persist=True 时原子落盘"""
        if keys is not None and len(keys) == 0:
            return {}

        slot = await self._get_or_create_slot(session_id)
        origin: str = await slot.page.evaluate("() => window.location.origin")
        if not origin or origin == "null":
            return {}

        wanted = [str(k) for k in keys] if keys is not None else None
        entries: Dict[str, str] = await slot.page.evaluate(
            """(wantedKeys) => {
                const out = {};
                if (Array.isArray(wantedKeys)) {
                    for (const k of wantedKeys) {
                        const v = window.localStorage.getItem(k);
                        if (v !== null) out[k] = v;
                    }
                } else {
                    for (let i = 0; i < window.localStorage.length; i++) {
                        const k = window.localStorage.key(i);
                        if (k !== null) out[k] = window.localStorage.getItem(k) ?? "";
                    }
                }
                return out;
            }""",
            wanted,
        )
        data_by_origin = {origin: entries} if entries else {}

        if persist:
            if self._storage_dir is None:
                raise RuntimeError("local_storage_dir_not_configured")
            meta = await self.save_local_storage_to_disk(
                session_id,
                data_by_origin,
                keys=keys,
            )
            return {"origins": data_by_origin, "meta": meta}

        return data_by_origin

    async def load_local_storage(
        self,
        session_id: str,
        data_by_origin: Optional[Dict[str, Dict[str, str]]] = None,
        *,
        keys: Optional[Sequence[str]] = None,
        origins: Optional[Sequence[str]] = None,
        reload_after: bool = False,
        from_disk: bool = False,
    ) -> None:
        """向当前同源页面恢复 localStorage（支持直接传字典或从 local_storage.json 读取）"""
        source_data = data_by_origin
        if from_disk:
            source_data = await self.load_local_storage_from_disk(
                session_id,
                origins=origins,
                keys=keys,
            )
        if not source_data:
            return

        slot = await self._get_or_create_slot(session_id)
        origin: str = await slot.page.evaluate("() => window.location.origin")
        if not origin or origin == "null":
            return
        if origins is not None and origin not in set(origins):
            return

        entries = source_data.get(origin)
        if not entries:
            return

        allowed = set(keys) if keys is not None else None
        filtered = {
            str(k): str(v)
            for k, v in entries.items()
            if allowed is None or k in allowed
        }
        if not filtered:
            return

        await slot.page.evaluate(
            """(items) => {
                for (const [k, v] of Object.entries(items)) {
                    window.localStorage.setItem(k, v);
                }
            }""",
            filtered,
        )

    async def save_local_storage_to_disk(
        self,
        session_id: str,
        incoming_by_origin: Dict[str, Dict[str, str]],
        *,
        keys: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        if self._storage_dir is None:
            raise RuntimeError("local_storage_dir_not_configured")

        async with self._storage_lock(session_id):
            path = self._local_storage_path(session_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            allowed_keys = set(keys) if keys is not None else None

            merged_origins: Dict[str, Dict[str, str]] = {}
            if path.exists():
                old_payload = json.loads(path.read_text(encoding="utf-8"))
                for origin, entries in (old_payload.get("origins") or {}).items():
                    if isinstance(entries, dict):
                        merged_origins[origin] = {str(k): str(v) for k, v in entries.items()}

            for origin, entries in incoming_by_origin.items():
                if not isinstance(entries, dict):
                    continue
                target = merged_origins.setdefault(origin, {})
                for k, v in entries.items():
                    if allowed_keys is not None and k not in allowed_keys:
                        continue
                    target[str(k)] = str(v)

            payload = {
                "session_id": session_id,
                "saved_at": time.time(),
                "origins": merged_origins,
            }
            raw = json.dumps(payload, ensure_ascii=False, indent=2)

            if self._atomic_write:
                tmp = path.with_suffix(".tmp")
                tmp.write_text(raw, encoding="utf-8")
                os.replace(tmp, path)
            else:
                path.write_text(raw, encoding="utf-8")

            digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
            return {
                "origin_count": len(merged_origins),
                "key_count": sum(len(v) for v in merged_origins.values()),
                "origins": sorted(merged_origins.keys()),
                "digest_prefix": digest,
            }

    async def load_local_storage_from_disk(
        self,
        session_id: str,
        *,
        origins: Optional[Sequence[str]] = None,
        keys: Optional[Sequence[str]] = None,
    ) -> Dict[str, Dict[str, str]]:
        if self._storage_dir is None:
            return {}

        async with self._storage_lock(session_id):
            path = self._local_storage_path(session_id)
            if not path.exists():
                return {}

            payload = json.loads(path.read_text(encoding="utf-8"))
            saved_at = float(payload.get("saved_at", 0))
            if self._storage_ttl_seconds > 0 and (time.time() - saved_at) > self._storage_ttl_seconds:
                return {}

            raw_origins: Dict[str, Dict[str, str]] = payload.get("origins") or {}
            allowed_origins = set(origins) if origins is not None else None
            allowed_keys = set(keys) if keys is not None else None

            result: Dict[str, Dict[str, str]] = {}
            for origin, entries in raw_origins.items():
                if allowed_origins is not None and origin not in allowed_origins:
                    continue
                if not isinstance(entries, dict):
                    continue
                filtered = {
                    str(k): str(v)
                    for k, v in entries.items()
                    if allowed_keys is None or k in allowed_keys
                }
                if filtered:
                    result[origin] = filtered
            return result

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
        await self._guard_challenge(session_id, "extract_by_rules:pre")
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
                await self._guard_challenge(session_id, "extract_by_rules:on_error")
                raise RuntimeError(f"rule_extract_failed:{field_name}:selectors={rule.selectors}")

            result[field_name] = self._apply_transform(matched_value, rule.transform)

        await self._guard_challenge(session_id, "extract_by_rules:post")
        return result

    async def fill_by_rules(
        self, session_id: str, rules: Dict[str, FillRule], state_vars: Dict[str, Any]
    ) -> Dict[str, Any]:
        slot = await self._get_or_create_slot(session_id)
        await self._guard_challenge(session_id, "fill_by_rules:pre")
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
                    await self._guard_challenge(session_id, "fill_by_rules:on_error")
                    raise RuntimeError(f"rule_fill_failed:{field_name}:selectors={rule.selectors}")
                summary[field_name] = {"filled": False, "secret": rule.secret}
                continue

            summary[field_name] = {
                "filled": True,
                "secret": rule.secret,
                "value": "***" if rule.secret else rendered_value,
            }

        await self._guard_challenge(session_id, "fill_by_rules:post")
        return summary

    async def click_and_expect_response(
        self, web_url: str, session_id: str, rule: ClickActionRule, state_vars: Dict[str, Any]
    ) -> Dict[str, Any]:
        slot = await self._get_or_create_slot(session_id)
        await self._guard_challenge(session_id, "click_and_expect_response:pre")
        page = slot.page

        if rule.parent_click_selectors:
            for selector in rule.parent_click_selectors:
                locator = page.locator(selector).first
                if await locator.count() > 0:
                    await locator.click()

        target_locator = None
        for selector in rule.selectors:
            locator = page.locator(selector).first
            if await locator.count() > 0:
                target_locator = locator
                break

        if target_locator is None:
            if rule.required:
                await self._guard_challenge(session_id, "click_and_expect_response:on_error")
                raise RuntimeError(f"rule_click_failed:selectors={rule}")
            return {"clicked": False, "matched_response": None}

        rendered_pattern = (
            rule.url_pattern.format_map(_StrictVarDict(state_vars))
            if rule.url_pattern
            else None
        )
        expected_method = rule.method.upper() if rule.method else None
        expect_http = bool(rendered_pattern or expected_method)

        if rule.hover_first:
            await target_locator.hover()

        if not expect_http:
            await target_locator.click()
            await self._guard_challenge(session_id, "click_and_expect_response:post")
            return {
                "clicked": True,
                "matched_response": None,
                "url": None,
                "status": None,
                "ok": True,
                "body": None,
            }

        def _predicate(resp: Response) -> bool:
            if expected_method and resp.request.method.upper() != expected_method:
                return False
            if not rendered_pattern:
                return True

            matcher = CompiledUrlMatcher([rendered_pattern])
            url = resp.url.replace(web_url, "")
            return matcher.match(url)

        try:
            async with page.expect_response(_predicate, timeout=rule.timeout_ms) as resp_info:
                await target_locator.click()

            response = await resp_info.value
        except HumanChallengeDetectedError:
            raise
        except Exception:
            await self._guard_challenge(session_id, "click_and_expect_response:on_error")
            raise

        raw_text = await response.text()

        parsed_body: Any = raw_text
        if rule.parse_json:
            try:
                parsed_body = json.loads(raw_text)
            except json.JSONDecodeError:
                parsed_body = raw_text

        await self._guard_challenge(session_id, "click_and_expect_response:post")
        return {
            "clicked": True,
            "matched_response": True,
            "url": response.url,
            "status": response.status,
            "ok": response.ok,
            "body": parsed_body,
        }

    async def clear_memory_session(self, session_id: str) -> None:
        self._slots.pop(session_id, None)
        self._storage_locks.pop(session_id, None)
        monitor = self._slot_monitors.pop(session_id, None)
        if monitor is not None:
            monitor.clear()

    def _session_storage_dir(self, session_id: str) -> Optional[Path]:
        if self._storage_dir is None:
            return None
        safe_id = session_id.replace(":", "_").replace("/", "_")
        return self._storage_dir / safe_id

    async def delete_session_storage(self, session_id: str) -> Dict[str, bool]:
        """按 session_id 删除本地保存的 cookies.json、local_storage.json 及目录"""
        result = {"cookies": False, "local_storage": False, "dir_removed": False}
        session_dir = self._session_storage_dir(session_id)
        if session_dir is None or not session_dir.exists():
            return result

        async with self._storage_lock(session_id):
            result["cookies"] = (session_dir / "cookies.json").exists()
            result["local_storage"] = (session_dir / "local_storage.json").exists()
            shutil.rmtree(session_dir)
            result["dir_removed"] = True

        return result
