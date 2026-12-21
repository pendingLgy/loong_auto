from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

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
    """解析并归一化流程配置、节点 URL、填值/抓取/点击动作规则与失败/Cookie/localStorage 策略"""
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
                url_pattern=raw_click.get("url_pattern"),
                method=raw_click.get("method"),
                timeout_ms=int(raw_click.get("timeout_ms", 10000)),
                parse_json=bool(raw_click.get("parse_json", True)),
                required=bool(raw_click.get("required", True)),
                response_var=raw_click.get("response_var"),
            )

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

        nodes.append(
            FlowNodeConfig(
                node_id=n["node_id"],
                node_name=n.get("node_name", n["node_id"]),
                url=node_url,
                fill_rules=fill_rules,
                extract_rules=rules,
                click_action=click_action,
                extract_prompt=prompt,
                continue_on_success=bool(n.get("continue_on_success", True)),
                on_failure=failure,
                cookies=cookies,
                local_storage=local_storage,
            )
        )

    return FlowConfig(
        flow_name=raw["flow_name"],
        version=str(raw["version"]),
        description=raw.get("description", ""),
        session_persistence=persistence,
        nodes=nodes,
    )


class FlowExecutionEngine:
    """无内置 Agent 的宿主执行器：节点级 URL 导航、遇 extract_prompt 挂起续跑、终态清理内存"""

    def __init__(self, browser: BrowserSessionPort) -> None:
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

    async def clear_session_memory(
        self,
        session_id: str,
        *,
        purge_persisted_cookies: bool = False,
    ) -> Dict[str, Any]:
        """清理进程内存中的 session 状态（checkpoints、store 缓存引用、浏览器内存态、session 锁）"""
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

        lock = self._session_locks.pop(session_id, None)
        if lock is not None and lock.locked():
            lock.release()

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
        await lock.acquire()
        try:
            result = await self._execute_locked(
                flow=flow,
                store=store,
                ls_store=ls_store,
                session_id=session_id,
                initial_vars=initial_vars,
                resume=resume,
            )
        finally:
            if lock.locked():
                lock.release()

        if clear_memory_on_finish and result.get("status") != FlowStatus.AWAITING_AGENT.value:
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
                                reload_after=node.local_storage.reload_after,
                                from_disk=False,
                            )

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
                            session_id, node.click_action, state_vars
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

                except Exception as exc:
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


class MockBrowserSession:
    def __init__(self) -> None:
        self._cookies: Dict[str, List[CookieRecord]] = {}
        self._local_storage: Dict[str, Dict[str, Dict[str, str]]] = {}
        self.navigated_urls: Dict[str, List[str]] = {}
        self.filled_history: Dict[str, List[Dict[str, Any]]] = {}
        self.clicked_history: Dict[str, List[Dict[str, Any]]] = {}

    async def navigate(self, session_id: str, url: str) -> None:
        self.navigated_urls.setdefault(session_id, []).append(url)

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
        self, session_id: str, rule: ClickActionRule, state_vars: Dict[str, Any]
    ) -> Dict[str, Any]:
        self.clicked_history.setdefault(session_id, []).append(
            {"method": rule.method, "url_pattern": rule.url_pattern, "selectors": list(rule.selectors)}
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
        self.filled_history.pop(session_id, None)
        self.clicked_history.pop(session_id, None)
