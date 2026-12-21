from typing import Dict, Any, Optional, Sequence, List

from loong_local.tools.web_auto.auto_model import FillRule, ClickActionRule, CookieRecord, FieldRule
from loong_local.tools.web_auto.sse_hub import GlobalSseHub


class MockBrowserSession:
    def __init__(self, sse_hub: Optional[GlobalSseHub] = None) -> None:
        self._cookies: Dict[str, List[CookieRecord]] = {}
        self._local_storage: Dict[str, Dict[str, Dict[str, str]]] = {}
        self.sse_hub = sse_hub or GlobalSseHub()
        self.navigated_urls: Dict[str, List[str]] = {}
        self.reloaded_sessions: Dict[str, int] = {}
        self.filled_history: Dict[str, List[Dict[str, Any]]] = {}
        self.clicked_history: Dict[str, List[Dict[str, Any]]] = {}

    async def navigate(self, session_id: str, url: str) -> None:
        self.navigated_urls.setdefault(session_id, []).append(url)

    async def reload(self, session_id: str) -> None:
        self.reloaded_sessions[session_id] = self.reloaded_sessions.get(session_id, 0) + 1

    async def load_cookies(self, session_id: str, cookies: List[CookieRecord]) -> None:
        self._cookies[session_id] = list(cookies)

    async def dump_cookies(self, session_id: str) -> List[CookieRecord]:
        return list(self._cookies.get(session_id, []))

    async def dump_local_storage(
        self,
        session_id: str,
        keys: Optional[Sequence[str]] = None,
        *,
        persist: bool = False,
    ) -> Dict[str, Any]:
        stored = self._local_storage.get(session_id, {})
        if keys is None:
            return dict(stored)
        allowed = set(keys)
        return {
            origin: {k: v for k, v in entries.items() if k in allowed}
            for origin, entries in stored.items()
        }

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
        if not data_by_origin:
            return
        target = self._local_storage.setdefault(session_id, {})
        allowed_keys = set(keys) if keys is not None else None
        allowed_origins = set(origins) if origins is not None else None
        for origin, entries in data_by_origin.items():
            if allowed_origins is not None and origin not in allowed_origins:
                continue
            origin_map = target.setdefault(origin, {})
            for k, v in entries.items():
                if allowed_keys is None or k in allowed_keys:
                    origin_map[k] = v
        if reload_after:
            await self.reload(session_id)

    async def extract_by_rules(
        self, session_id: str, rules: Dict[str, FieldRule], state_vars: Dict[str, Any]
    ) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for field_name, rule in rules.items():
            val = f"val_from_{rule.selectors[0]}" if rule.selectors else None
            if rule.transform == "trim" and isinstance(val, str):
                val = val.strip()
            out[field_name] = val
        return out

    async def fill_by_rules(
        self, session_id: str, rules: Dict[str, FillRule], state_vars: Dict[str, Any]
    ) -> Dict[str, Any]:
        summary: Dict[str, Any] = {}
        records = self.filled_history.setdefault(session_id, [])
        for field_name, rule in rules.items():
            records.append({"field": field_name, "selectors": list(rule.selectors), "secret": rule.secret})
            summary[field_name] = {
                "filled": True,
                "secret": rule.secret,
                "value": "***" if rule.secret else rule.value,
            }
        return summary

    async def click_and_expect_response(
        self,
        web_url: str,
        session_id: str,
        rule: ClickActionRule,
        state_vars: Dict[str, Any],
    ) -> Dict[str, Any]:
        self.clicked_history.setdefault(session_id, []).append(
            {
                "web_url": web_url,
                "method": rule.method,
                "url_pattern": rule.url_pattern,
                "selectors": list(rule.selectors),
            }
        )
        return {
            "clicked": True,
            "url": rule.url_pattern or "",
            "status": 200,
            "ok": True,
            "body": {},
        }

    async def clear_memory_session(self, session_id: str) -> None:
        self._cookies.pop(session_id, None)
        self._local_storage.pop(session_id, None)
        self.navigated_urls.pop(session_id, None)
        self.reloaded_sessions.pop(session_id, None)
        self.filled_history.pop(session_id, None)
        self.clicked_history.pop(session_id, None)
        self.sse_hub.clear_session(session_id)
