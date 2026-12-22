from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set

from loguru import logger

from loong_local.tools.web_auto.auto_model import (
    AgentResumePayload,
    BrowserSessionPort,
    ClickActionRule,
    CookiePolicy,
    CookieRecord,
    FailurePolicy,
    FailureStrategy,
    FieldRule,
    FillRule,
    FlowConfig,
    FlowNodeConfig,
    FlowStatus,
    LocalStoragePolicy,
    SessionPersistenceConfig,
)
from loong_local.tools.web_auto.challege_guard.integration import (
    HumanChallengeDetectedError,
)


class SessionCookieStore:
    """按 session_id 隔离的 Cookie 持久化存储（原子写 + TTL 过滤 + 摘要脱敏）"""

    def __init__(self, config: SessionPersistenceConfig) -> None:
        self._config = config
        self._base = Path(config.storage_dir)
        self._base.mkdir(parents=True, exist_ok=True)
        self._locks: Dict[str, asyncio.Lock] = {}

    def _lock_for(self, session_id: str) -> asyncio.Lock:
        if session_id not in self._locks:
            self._locks[session_id] = asyncio.Lock()
        return self._locks[session_id]

    def _cookie_path(self, session_id: str) -> Path:
        safe_id = session_id.replace(":", "_").replace("/", "_")
        return self._base / safe_id / "cookies.json"

    async def load(self, session_id: str, domains: Optional[List[str]] = None) -> List[CookieRecord]:
        async with self._lock_for(session_id):
            path = self._cookie_path(session_id)
            if not path.exists():
                return []
            payload = json.loads(path.read_text(encoding="utf-8"))
            saved_at = float(payload.get("saved_at", 0))
            if self._config.cookie_ttl_seconds > 0 and (time.time() - saved_at) > self._config.cookie_ttl_seconds:
                return []

            allow_domains = set(domains or self._config.default_domain_allowlist)
            now = time.time()
            records: List[CookieRecord] = []
            for item in payload.get("cookies", []):
                domain = item.get("domain", "")
                if allow_domains and domain not in allow_domains:
                    continue
                expires = item.get("expires")
                if expires is not None and float(expires) < now:
                    continue
                records.append(
                    CookieRecord(
                        name=item["name"],
                        value=item["value"],
                        domain=domain,
                        path=item.get("path", "/"),
                        expires=expires,
                        http_only=bool(item.get("http_only", False)),
                    )
                )
            return records

    async def save_merge(
        self,
        session_id: str,
        incoming: List[CookieRecord],
        domains: Optional[List[str]] = None,
        names: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        async with self._lock_for(session_id):
            path = self._cookie_path(session_id)
            path.parent.mkdir(parents=True, exist_ok=True)

            allow_domains = set(domains or self._config.default_domain_allowlist)
            allow_names = set(names or [])

            existing_map: Dict[tuple[str, str, str], CookieRecord] = {}
            if path.exists():
                old_payload = json.loads(path.read_text(encoding="utf-8"))
                for item in old_payload.get("cookies", []):
                    rec = CookieRecord(
                        name=item["name"],
                        value=item["value"],
                        domain=item.get("domain", ""),
                        path=item.get("path", "/"),
                        expires=item.get("expires"),
                        http_only=bool(item.get("http_only", False)),
                    )
                    existing_map[(rec.domain, rec.path, rec.name)] = rec

            for rec in incoming:
                if allow_domains and rec.domain not in allow_domains:
                    continue
                if allow_names and rec.name not in allow_names:
                    continue
                existing_map[(rec.domain, rec.path, rec.name)] = rec

            merged = [
                {
                    "name": r.name,
                    "value": r.value,
                    "domain": r.domain,
                    "path": r.path,
                    "expires": r.expires,
                    "http_only": r.http_only,
                }
                for r in existing_map.values()
            ]
            payload = {"session_id": session_id, "saved_at": time.time(), "cookies": merged}

            raw = json.dumps(payload, ensure_ascii=False, indent=2)
            if self._config.atomic_write:
                tmp = path.with_suffix(".tmp")
                tmp.write_text(raw, encoding="utf-8")
                os.replace(tmp, path)
            else:
                path.write_text(raw, encoding="utf-8")

            digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
            return {
                "cookie_count": len(merged),
                "domains": sorted({r["domain"] for r in merged}),
                "digest_prefix": digest,
            }


class SessionLocalStorageStore:
    """按 session_id 隔离的 localStorage 持久化存储（原子写 + TTL 过滤 + 指定 key 合并）"""

    def __init__(self, config: SessionPersistenceConfig) -> None:
        self._config = config
        self._base = Path(config.storage_dir)
        self._base.mkdir(parents=True, exist_ok=True)
        self._locks: Dict[str, asyncio.Lock] = {}

    def _lock_for(self, session_id: str) -> asyncio.Lock:
        if session_id not in self._locks:
            self._locks[session_id] = asyncio.Lock()
        return self._locks[session_id]

    def _storage_path(self, session_id: str) -> Path:
        safe_id = session_id.replace(":", "_").replace("/", "_")
        return self._base / safe_id / "local_storage.json"

    async def load(
        self,
        session_id: str,
        *,
        origins: Optional[Sequence[str]] = None,
        keys: Optional[Sequence[str]] = None,
    ) -> Dict[str, Dict[str, str]]:
        async with self._lock_for(session_id):
            path = self._storage_path(session_id)
            if not path.exists():
                return {}
            payload = json.loads(path.read_text(encoding="utf-8"))
            saved_at = float(payload.get("saved_at", 0))
            if self._config.cookie_ttl_seconds > 0 and (time.time() - saved_at) > self._config.cookie_ttl_seconds:
                return {}

            raw_origins: Dict[str, Dict[str, str]] = payload.get("origins") or {}
            allowed_origins = set(origins) if origins else None
            allowed_keys = set(keys) if keys else None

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

    async def save_merge(
        self,
        session_id: str,
        incoming_by_origin: Dict[str, Dict[str, str]],
        *,
        origins: Optional[Sequence[str]] = None,
        keys: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        async with self._lock_for(session_id):
            path = self._storage_path(session_id)
            path.parent.mkdir(parents=True, exist_ok=True)

            allowed_origins = set(origins) if origins else None
            allowed_keys = set(keys) if keys else None

            merged_origins: Dict[str, Dict[str, str]] = {}
            if path.exists():
                old_payload = json.loads(path.read_text(encoding="utf-8"))
                for origin, entries in (old_payload.get("origins") or {}).items():
                    if isinstance(entries, dict):
                        merged_origins[origin] = {str(k): str(v) for k, v in entries.items()}

            for origin, entries in incoming_by_origin.items():
                if allowed_origins is not None and origin not in allowed_origins:
                    continue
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

            if self._config.atomic_write:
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


def parse_flow_config(raw: Dict[str, Any]) -> FlowConfig:
    """解析并归一化流程配置、节点 URL、填值/抓取/点击动作规则与失败/Cookie/localStorage/SSE 策略"""
    persistence_raw = raw.get("session_persistence") or {}
    persistence = SessionPersistenceConfig(
        storage_dir=persistence_raw.get("storage_dir", "./session_cookies"),
        default_domain_allowlist=list(persistence_raw.get("default_domain_allowlist") or []),
        cookie_ttl_seconds=int(persistence_raw.get("cookie_ttl_seconds", 3600)),
        atomic_write=bool(persistence_raw.get("atomic_write", True)),
    )

    nodes: List[FlowNodeConfig] = []
    for n in raw.get("nodes", []):
        fill_rules: Optional[Dict[str, FillRule]] = None
        raw_fill = n.get("fill_rules")
        if isinstance(raw_fill, dict):
            fill_rules = {}
            for field_name, spec in raw_fill.items():
                if isinstance(spec, dict):
                    selectors = list(
                        spec.get("selectors") or ([] if not spec.get("selector") else [spec["selector"]])
                    )
                    fill_rules[field_name] = FillRule(
                        selectors=selectors,
                        value=str(spec.get("value", "")),
                        clear_first=bool(spec.get("clear_first", True)),
                        required=bool(spec.get("required", True)),
                        secret=bool(spec.get("secret", False)),
                    )

        rules: Optional[Dict[str, FieldRule]] = None
        raw_rules = n.get("extract_rules")
        if isinstance(raw_rules, dict):
            rules = {}
            for field_name, spec in raw_rules.items():
                if isinstance(spec, str):
                    rules[field_name] = FieldRule(selectors=[spec], attr="text", required=True)
                elif isinstance(spec, dict):
                    selectors = list(
                        spec.get("selectors") or ([] if not spec.get("selector") else [spec["selector"]])
                    )
                    rules[field_name] = FieldRule(
                        selectors=selectors,
                        attr=spec.get("attr", "text"),
                        transform=spec.get("transform"),
                        required=bool(spec.get("required", True)),
                    )

        click_action: Optional[ClickActionRule] = None
        raw_click = n.get("click_action")
        if isinstance(raw_click, dict):
            selectors = list(
                raw_click.get("selectors") or ([] if not raw_click.get("selector") else [raw_click["selector"]])
            )
            click_action = ClickActionRule(
                selectors=selectors,
                hover_first=bool(raw_click.get("hover_first", False)),
                url_pattern=raw_click.get("url_pattern"),
                method=raw_click.get("method"),
                timeout_ms=int(raw_click.get("timeout_ms", 10000)),
                parse_json=bool(raw_click.get("parse_json", True)),
                required=bool(raw_click.get("required", True)),
                response_var=raw_click.get("response_var"),
                parent_click_selectors=raw_click.get("parent_click_selectors"),
            )

        sse_cfg: Optional[Dict[str, Any]] = None
        raw_sse = n.get("sse")
        if isinstance(raw_sse, dict) and raw_sse:
            sse_cfg = dict(raw_sse)

        fail_raw = n.get("on_failure") or {}
        failure = FailurePolicy(
            strategy=FailureStrategy(fail_raw.get("strategy", FailureStrategy.RETURN_DIRECT.value)),
            retry_count=int(fail_raw.get("retry_count", 0)),
        )

        cookie_raw = n.get("cookies") or {}
        cookies = CookiePolicy(
            load=bool(cookie_raw.get("load", False)),
            save=bool(cookie_raw.get("save", False)),
            domains=list(cookie_raw.get("domains") or []),
            names=list(cookie_raw.get("names") or []),
            require_present=list(cookie_raw.get("require_present") or []),
            on_missing=cookie_raw.get("on_missing", "return_direct"),
        )

        ls_raw = n.get("local_storage") or {}
        local_storage = LocalStoragePolicy(
            load=bool(ls_raw.get("load", False)),
            save=bool(ls_raw.get("save", False)),
            origins=list(ls_raw.get("origins") or []),
            keys=list(ls_raw.get("keys") or []),
            reload_after=bool(ls_raw.get("reload_after", False)),
        )

        prompt = n.get("extract_prompt")
        if isinstance(prompt, str) and not prompt.strip():
            prompt = None

        raw_url = n.get("url")
        node_url = raw_url.strip() if isinstance(raw_url, str) and raw_url.strip() else None

        node_kwargs: Dict[str, Any] = {
            "node_id": n["node_id"],
            "node_name": n.get("node_name", n["node_id"]),
            "url": node_url,
            "fill_rules": fill_rules,
            "extract_rules": rules,
            "click_action": click_action,
            "extract_prompt": prompt,
            "continue_on_success": bool(n.get("continue_on_success", True)),
            "on_failure": failure,
            "cookies": cookies,
            "local_storage": local_storage,
        }
        if "reload" in FlowNodeConfig.__dataclass_fields__:
            node_kwargs["reload"] = bool(n.get("reload", False))
        if "sse" in FlowNodeConfig.__dataclass_fields__:
            node_kwargs["sse"] = sse_cfg

        nodes.append(FlowNodeConfig(**node_kwargs))

    return FlowConfig(
        flow_name=raw["flow_name"],
        version=str(raw["version"]),
        description=raw.get("description", ""),
        web_url=raw.get("web_url", ""),
        session_persistence=persistence,
        nodes=nodes,
    )


class FlowExecutionEngine:
    """无内置 Agent 的宿主执行器：节点级 URL 导航、遇 extract_prompt 挂起续跑、终态清理内存"""

    def __init__(
        self,
        browser: BrowserSessionPort,
    ) -> None:
        self._browser = browser
        self._session_locks: Dict[str, asyncio.Lock] = {}
        self._checkpoints: Dict[str, Dict[str, Any]] = {}
        self._session_stores: Dict[str, SessionCookieStore] = {}
        self._local_storage_stores: Dict[str, SessionLocalStorageStore] = {}

    def _session_lock(self, session_id: str) -> asyncio.Lock:
        if session_id not in self._session_locks:
            self._session_locks[session_id] = asyncio.Lock()
        return self._session_locks[session_id]

    @staticmethod
    def _check_required_cookies(cookies: List[CookieRecord], required_names: List[str]) -> bool:
        present = {c.name for c in cookies if c.value}
        return all(name in present for name in required_names)

    @staticmethod
    def _render_url(url_template: str, state_vars: Dict[str, Any]) -> str:
        class _StrictDict(dict):
            def __missing__(self, key: str) -> str:
                raise ValueError(f"missing_url_var:{key}")

        return url_template.format_map(_StrictDict(state_vars))

    @staticmethod
    def _effective_delay_s(base_ms: int, speed: float) -> float:
        if base_ms <= 0:
            return 0.0
        factor = speed if speed > 0 else 1.0
        return (base_ms / 1000.0) / factor

    async def _capture_challenge_screenshot(
        self,
        session_id: str,
        node_id: str,
        *,
        output_dir: str = "./challenge_screenshots",
        include_base64: bool = True,
        full_page: bool = False,
    ) -> Dict[str, Any]:
        raw = getattr(self._browser, "raw_session", self._browser)
        slots = getattr(raw, "_slots", None)
        slot = slots.get(session_id) if isinstance(slots, dict) else None
        page = getattr(slot, "page", None) if slot is not None else None
        if page is None:
            return {
                "path": None,
                "mime_type": "image/png",
                "base64": None,
                "error": "slot_page_unavailable",
            }
        try:
            out_dir = Path(output_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
            safe_sid = session_id.replace(":", "_").replace("/", "_")
            safe_node = node_id.replace(":", "_").replace("/", "_")
            file_path = out_dir / f"{safe_sid}_{safe_node}_{ts}.png"

            # 等一到两帧合成提交，避免刚跳转/reload 时截到空白缓冲
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=3000)
                await page.evaluate(
                    "() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))"
                )
            except Exception:
                pass

            raw_bytes: bytes = await page.screenshot(
                path=str(file_path),
                full_page=full_page,
                animations="disabled",
            )
            return {
                "path": str(file_path),
                "mime_type": "image/png",
                "base64": base64.b64encode(raw_bytes).decode("ascii") if include_base64 else None,
                "error": None,
            }
        except Exception as exc:
            return {
                "path": None,
                "mime_type": "image/png",
                "base64": None,
                "error": f"screenshot_failed:{exc}",
            }

    async def clear_session_memory(
        self,
        session_id: str,
        *,
        purge_persisted_cookies: bool = False,
    ) -> Dict[str, Any]:
        """清理进程内存中的 session 状态（checkpoints、store 缓存引用、浏览器内存态、SSE Hub、session 锁）"""
        removed_tokens = [
            token for token, ckpt in self._checkpoints.items() if ckpt.get("session_id") == session_id
        ]
        for token in removed_tokens:
            self._checkpoints.pop(token, None)

        store = self._session_stores.pop(session_id, None)
        if store is not None:
            store._locks.pop(session_id, None)

        ls_store = self._local_storage_stores.pop(session_id, None)
        if ls_store is not None:
            ls_store._locks.pop(session_id, None)

        clear_fn = getattr(self._browser, "clear_memory_session", None)
        if callable(clear_fn):
            await clear_fn(session_id)

        purged_disk = False
        if purge_persisted_cookies:
            if store is not None:
                cookie_path = store._cookie_path(session_id)
                if cookie_path.exists():
                    cookie_path.unlink()
                    purged_disk = True
            if ls_store is not None:
                ls_path = ls_store._storage_path(session_id)
                if ls_path.exists():
                    ls_path.unlink()
                    purged_disk = True

        self._session_locks.pop(session_id, None)

        return {
            "session_id": session_id,
            "cleared_checkpoints": len(removed_tokens),
            "cleared_store_cache": store is not None or ls_store is not None,
            "purged_persisted_cookies": purged_disk,
        }

    async def execute(
        self,
        flow: FlowConfig,
        session_id: str,
        initial_vars: Optional[Dict[str, Any]] = None,
        resume: Optional[AgentResumePayload] = None,
        *,
        clear_memory_on_finish: bool = True,
        purge_persisted_cookies: bool = False,
        challenge_screenshot_dir: str = "./challenge_screenshots",
        include_challenge_screenshot_base64: bool = True,
    ) -> Dict[str, Any]:
        store = self._session_stores.get(session_id)
        if store is None:
            store = SessionCookieStore(flow.session_persistence)
            self._session_stores[session_id] = store

        ls_store = self._local_storage_stores.get(session_id)
        if ls_store is None:
            ls_store = SessionLocalStorageStore(flow.session_persistence)
            self._local_storage_stores[session_id] = ls_store

        lock = self._session_lock(session_id)
        async with lock:
            result = await self._execute_locked(
                flow=flow,
                store=store,
                ls_store=ls_store,
                session_id=session_id,
                initial_vars=initial_vars,
                resume=resume,
                challenge_screenshot_dir=challenge_screenshot_dir,
                include_challenge_screenshot_base64=include_challenge_screenshot_base64,
            )

        if clear_memory_on_finish and result.get("status") not in (
            FlowStatus.AWAITING_AGENT.value,
            "challenge_blocked",
        ):
            result["memory_cleanup"] = await self.clear_session_memory(
                session_id,
                purge_persisted_cookies=purge_persisted_cookies,
            )

        return result

    async def _execute_locked(
        self,
        flow: FlowConfig,
        store: SessionCookieStore,
        ls_store: SessionLocalStorageStore,
        session_id: str,
        initial_vars: Optional[Dict[str, Any]] = None,
        resume: Optional[AgentResumePayload] = None,
        *,
        challenge_screenshot_dir: str = "./challenge_screenshots",
        include_challenge_screenshot_base64: bool = True,
    ) -> Dict[str, Any]:
        if resume is not None:
            ckpt = self._checkpoints.pop(resume.resume_token, None)
            if not ckpt or ckpt["session_id"] != session_id:
                return {
                    "status": FlowStatus.FAILED.value,
                    "flow_name": flow.flow_name,
                    "version": flow.version,
                    "session_id": session_id,
                    "error": "invalid_or_expired_resume_token",
                }
            node_index: int = ckpt["node_index"]
            attempt: int = ckpt["attempt"]
            resolved_url: Optional[str] = ckpt.get("url")
            state_vars: Dict[str, Any] = ckpt["state_vars"]
            extracted: Dict[str, Any] = ckpt["extracted"]
            history: List[Dict[str, Any]] = ckpt["history"]
            state_vars.update(resume.data)

            node = flow.nodes[node_index]
            outcome = await self._finalize_node(
                flow=flow,
                store=store,
                ls_store=ls_store,
                session_id=session_id,
                node=node,
                url=resolved_url,
                attempt=attempt,
                state_vars=state_vars,
                history=history,
                used_agent_callback=True,
                extracted=extracted,
            )
            if outcome is not None:
                return outcome
            start_index = node_index + 1
        else:
            state_vars = dict(initial_vars or {})
            history = []
            start_index = 0

        for idx in range(start_index, len(flow.nodes)):
            node = flow.nodes[idx]
            attempt = 0
            node_reload = bool(getattr(node, "reload", False))

            speed_cfg = flow.speed
            action_delay_s = self._effective_delay_s(speed_cfg.action_delay_ms, speed_cfg.speed)
            after_delay_s = self._effective_delay_s(speed_cfg.after_delay_ms, speed_cfg.speed)

            # fill_rules / click_action 之后
            if action_delay_s > 0:
                await asyncio.sleep(action_delay_s)

            # 节点收口后、进入下一节点前
            if after_delay_s > 0:
                await asyncio.sleep(after_delay_s)

            while True:
                attempt += 1
                try:
                    if node.cookies.load:
                        loaded_cookies = await store.load(session_id, domains=node.cookies.domains)
                        if loaded_cookies:
                            await self._browser.load_cookies(session_id, loaded_cookies)
                        if node.cookies.require_present and not self._check_required_cookies(
                            loaded_cookies, node.cookies.require_present
                        ):
                            if node.cookies.on_missing != "continue":
                                return {
                                    "status": FlowStatus.RETURNED_DIRECT.value,
                                    "flow_name": flow.flow_name,
                                    "version": flow.version,
                                    "session_id": session_id,
                                    "stopped_at_node": node.node_id,
                                    "reason": f"missing_required_cookies:{node.cookies.require_present}",
                                    "vars": state_vars,
                                    "history": history,
                                }

                    resolved_url = None
                    if node.url:
                        resolved_url = self._render_url(node.url, state_vars)
                        await self._browser.navigate(session_id, resolved_url)

                    if node.local_storage.load:
                        loaded_ls = await ls_store.load(
                            session_id,
                            origins=node.local_storage.origins or None,
                            keys=node.local_storage.keys or None,
                        )
                        if loaded_ls:
                            await self._browser.load_local_storage(
                                session_id,
                                loaded_ls,
                                keys=node.local_storage.keys or None,
                                origins=node.local_storage.origins or None,
                                from_disk=False,
                            )

                    should_reload = node_reload or (
                        node.local_storage.load and node.local_storage.reload_after
                    )
                    if should_reload:
                        reload_fn = getattr(self._browser, "reload", None)
                        if callable(reload_fn):
                            await reload_fn(session_id)
                        elif resolved_url:
                            await self._browser.navigate(session_id, resolved_url)

                    if node.fill_rules:
                        fill_summary = await self._browser.fill_by_rules(
                            session_id, node.fill_rules, state_vars
                        )
                        for field_name, info in fill_summary.items():
                            if info.get("filled") and not info.get("secret"):
                                state_vars[field_name] = info.get("value")

                    extracted: Dict[str, Any] = {}
                    if node.extract_rules:
                        extracted = await self._browser.extract_by_rules(
                            session_id, node.extract_rules, state_vars
                        )
                        state_vars.update(extracted)

                    if node.click_action is not None:
                        resp = await self._browser.click_and_expect_response(
                            flow.web_url, session_id, node.click_action, state_vars
                        )
                        var_name = node.click_action.response_var or f"{node.node_id}_response"
                        state_vars[var_name] = resp

                    if node.extract_prompt:
                        resume_token = f"ckpt_{uuid.uuid4().hex}"
                        self._checkpoints[resume_token] = {
                            "session_id": session_id,
                            "flow_name": flow.flow_name,
                            "version": flow.version,
                            "node_index": idx,
                            "attempt": attempt,
                            "url": resolved_url,
                            "state_vars": dict(state_vars),
                            "extracted": dict(extracted),
                            "history": list(history),
                        }
                        return {
                            "status": FlowStatus.AWAITING_AGENT.value,
                            "flow_name": flow.flow_name,
                            "version": flow.version,
                            "session_id": session_id,
                            "resume_token": resume_token,
                            "node_id": node.node_id,
                            "node_name": node.node_name,
                            "url": resolved_url,
                            "extract_prompt": node.extract_prompt,
                            "extracted": extracted,
                            "vars": state_vars,
                            "continue_on_success": node.continue_on_success,
                            "cookies_policy": {
                                "save": node.cookies.save,
                                "domains": node.cookies.domains,
                                "names": node.cookies.names,
                                "require_present": node.cookies.require_present,
                            },
                            "history": history,
                        }

                    outcome = await self._finalize_node(
                        flow=flow,
                        store=store,
                        ls_store=ls_store,
                        session_id=session_id,
                        node=node,
                        url=resolved_url,
                        attempt=attempt,
                        state_vars=state_vars,
                        history=history,
                        used_agent_callback=False,
                        extracted=extracted,
                    )
                    if outcome is not None:
                        return outcome
                    break

                except HumanChallengeDetectedError as exc:
                    logger.warning(f"human_challenge_detected: {exc}")
                    screenshot = await self._capture_challenge_screenshot(
                        session_id=session_id,
                        node_id=node.node_id,
                        output_dir=challenge_screenshot_dir,
                        include_base64=include_challenge_screenshot_base64,
                    )
                    challenge_info = {
                        "url": exc.result.url,
                        "provider": exc.result.provider,
                        "score": exc.result.score,
                        "threshold": exc.result.threshold,
                        "reasons": list(exc.result.reasons),
                    }
                    history.append(
                        {
                            "node_id": node.node_id,
                            "node_name": node.node_name,
                            "attempt": attempt,
                            "error": str(exc),
                            "strategy": "challenge_blocked",
                            "challenge": challenge_info,
                            "screenshot_path": screenshot.get("path"),
                        }
                    )
                    return {
                        "status": "challenge_blocked",
                        "flow_name": flow.flow_name,
                        "version": flow.version,
                        "session_id": session_id,
                        "stopped_at_node": node.node_id,
                        "error": str(exc),
                        "challenge": challenge_info,
                        "screenshot": screenshot,
                        "vars": state_vars,
                        "history": history,
                    }

                except Exception as exc:
                    logger.exception(str(exc), exc_info=exc)

                    policy = node.on_failure
                    history.append(
                        {
                            "node_id": node.node_id,
                            "node_name": node.node_name,
                            "attempt": attempt,
                            "error": str(exc),
                            "strategy": policy.strategy.value,
                        }
                    )
                    if policy.strategy == FailureStrategy.RETRY and attempt <= policy.retry_count:
                        continue
                    return {
                        "status": (
                            FlowStatus.FAILED.value
                            if policy.strategy == FailureStrategy.RETRY
                            else FlowStatus.RETURNED_DIRECT.value
                        ),
                        "flow_name": flow.flow_name,
                        "version": flow.version,
                        "session_id": session_id,
                        "stopped_at_node": node.node_id,
                        "error": str(exc),
                        "vars": state_vars,
                        "history": history,
                    }

        return {
            "status": FlowStatus.COMPLETED.value,
            "flow_name": flow.flow_name,
            "version": flow.version,
            "session_id": session_id,
            "vars": state_vars,
            "history": history,
        }

    async def _finalize_node(
        self,
        flow: FlowConfig,
        store: SessionCookieStore,
        ls_store: SessionLocalStorageStore,
        session_id: str,
        node: FlowNodeConfig,
        url: Optional[str],
        attempt: int,
        state_vars: Dict[str, Any],
        history: List[Dict[str, Any]],
        used_agent_callback: bool,
        extracted: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        cookie_meta: Optional[Dict[str, Any]] = None
        if node.cookies.save:
            current_cookies = await self._browser.dump_cookies(session_id)
            if node.cookies.require_present and not self._check_required_cookies(
                current_cookies, node.cookies.require_present
            ):
                raise RuntimeError(f"login_cookie_missing:{node.cookies.require_present}")
            cookie_meta = await store.save_merge(
                session_id=session_id,
                incoming=current_cookies,
                domains=node.cookies.domains,
                names=node.cookies.names,
            )

        ls_meta: Optional[Dict[str, Any]] = None
        if node.local_storage.save:
            dumped_ls = await self._browser.dump_local_storage(
                session_id,
                keys=node.local_storage.keys or None,
                persist=False,
            )
            origins_payload = (
                dumped_ls.get("origins", dumped_ls)
                if isinstance(dumped_ls, dict)
                else {}
            )
            ls_meta = await ls_store.save_merge(
                session_id=session_id,
                incoming_by_origin=origins_payload,
                origins=node.local_storage.origins or None,
                keys=node.local_storage.keys or None,
            )

        history.append(
            {
                "node_id": node.node_id,
                "node_name": node.node_name,
                "url": url,
                "attempt": attempt,
                "extracted_keys": list(extracted.keys()),
                "resumed_from_external_agent": used_agent_callback,
                "continue_on_success": node.continue_on_success,
                "cookie_saved": cookie_meta,
                "local_storage_saved": ls_meta,
            }
        )

        if not node.continue_on_success:
            return {
                "status": FlowStatus.RETURNED_DIRECT.value,
                "flow_name": flow.flow_name,
                "version": flow.version,
                "session_id": session_id,
                "stopped_at_node": node.node_id,
                "vars": state_vars,
                "history": history,
            }
        return None
