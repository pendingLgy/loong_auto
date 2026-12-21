from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Dict

from loong_contracts.utils.uuid_util import uuid_str
from loong_local.tools.web_auto.auto_model import FlowStatus
from loong_local.tools.web_auto.flow_tool import FlowExecutionEngine, parse_flow_config
from loong_local.tools.web_auto.playwright_browser import PlaywrightBrowserSession

TARGET_LS_KEYS = ["loong.web.auth","loong.web.server-config"]
tmp_path  = Path(f"F:\\workspace\\code\\python\\loong_auto\\local\\.demo_session_cookies")

def _build_auth_flow_config(storage_dir: str):
    return parse_flow_config(
        {
            "flow_name": "security_token_and_login_flow",
            "version": "1.0.0",
            "description": "使用 flow_tool + PlaywrightBrowserSession 完成安全密钥校验、登录与凭证持久化",
            "session_persistence": {
                "storage_dir": storage_dir,
                "default_domain_allowlist": ["127.0.0.1"],
                "cookie_ttl_seconds": 3600,
                "atomic_write": True,
            },
            "nodes": [
                {
                    "node_id": "n_open_and_detect_password",
                    "node_name": "打开页面并探测密码框",
                    "url": "http://127.0.0.1:5173",
                    "extract_rules": {
                        "password_input": {
                            "selectors": ["input[type='password']:visible", "input[type='password']"],
                            "attr": "value",
                            "required": False,
                        }
                    },
                    "continue_on_success": True,
                },
                {
                    "node_id": "n_fill_security_key",
                    "node_name": "填入安全密钥",
                    "fill_rules": {
                        "password": {
                            "selectors": ["input[type='password']:visible", "input[type='password']"],
                            "value": "feEVnpc9LrPfEWjswTzXz3FAaPKLWwZqrp08aLlvF10",
                            "clear_first": True,
                            "required": False,
                            "secret": True,
                        }
                    },
                    "continue_on_success": True,
                },
                {
                    "node_id": "n_test_security_token",
                    "node_name": "测试安全密钥接口",
                    "click_action": {
                        "selectors": ["button[type='button']"],
                        "url_pattern": "/api/health/security_token",
                        "method": "GET",
                        "timeout_ms": 10000,
                        "parse_json": True,
                        "required": True,
                        "response_var": "test_security_resp",
                    },
                    "continue_on_success": True,
                },
                {
                    "node_id": "n_save_security_token",
                    "node_name": "保存安全密钥并监听接口",
                    "click_action": {
                        "selectors": ["button[type='submit']"],
                        "url_pattern": "/api/health/security_token",
                        "method": "GET",
                        "timeout_ms": 10000,
                        "parse_json": True,
                        "required": True,
                        "response_var": "save_security_resp",
                    },
                    "continue_on_success": True,
                },
                {
                    "node_id": "n_fill_login_form",
                    "node_name": "填写登录账号与密码",
                    "fill_rules": {
                        "username": {
                            "selectors": ["input[autocomplete='username']:visible", "input[autocomplete='username']"],
                            "value": "longgy",
                            "clear_first": True,
                            "required": False,
                            "secret": True,
                        },
                        "password": {
                            "selectors": ["input[type='password']:visible", "input[type='password']"],
                            "value": "123456789",
                            "clear_first": True,
                            "required": False,
                            "secret": True,
                        },
                    },
                    "continue_on_success": True,
                },
                {
                    "node_id": "n_do_login",
                    "node_name": "提交登录、监听响应并保存 Cookies 与指定 localStorage",
                    "click_action": {
                        "selectors": ["button[type='submit']:has-text('登录')"],
                        "url_pattern": "/api/cloud/common/api/auth/login",
                        "method": "POST",
                        "timeout_ms": 10000,
                        "parse_json": True,
                        "required": True,
                        "response_var": "do_login_resp",
                    },
                    "cookies": {
                        "save": True,
                        "domains": ["127.0.0.1"],
                    },
                    "local_storage": {
                        "save": True,
                        "origins": ["http://127.0.0.1:5173"],
                        "keys": TARGET_LS_KEYS,
                    },
                    "continue_on_success": False,
                },
            ],
        }
    )


async def test_execute_security_and_login_persists_cookies_and_local_storage() -> None:
    """登录后保存 cookies.json 与指定 localStorage keys，并在新会话中恢复校验"""
    storage_dir = tmp_path
    session = PlaywrightBrowserSession(
        headless=False,
        channel="chromium",
        storage_dir=str(storage_dir),
        storage_ttl_seconds=3600,
        atomic_write=True,
    )
    engine = FlowExecutionEngine(browser=session)
    flow = _build_auth_flow_config(str(storage_dir))
    sid = uuid_str()

    try:
        await session.start()

        result = await engine.execute(
            flow=flow,
            session_id=sid,
            clear_memory_on_finish=True,
        )

        assert result["status"] == FlowStatus.RETURNED_DIRECT.value
        assert result["stopped_at_node"] == "n_do_login"
        assert result["vars"]["test_security_resp"]["ok"] is True
        assert result["vars"]["save_security_resp"]["ok"] is True
        assert result["vars"]["do_login_resp"]["ok"] is True
        assert "password" not in result["vars"]

        # 校验磁盘已落盘 cookies 与 local_storage
        cookie_file = storage_dir / sid / "cookies.json"
        ls_file = storage_dir / sid / "local_storage.json"
        assert cookie_file.exists()
        assert ls_file.exists()

        ls_payload: Dict[str, Any] = json.loads(ls_file.read_text(encoding="utf-8"))
        saved_entries = ls_payload.get("origins", {}).get("http://127.0.0.1:5173", {})
        assert set(saved_entries.keys()).issubset(set(TARGET_LS_KEYS))
        assert "loong.web.auth" in saved_entries

        # 新会话恢复 cookies 与指定 localStorage keys
        restore_sid = uuid_str()
        await session.navigate(restore_sid, "http://127.0.0.1:5173")
        saved_cookies = json.loads(cookie_file.read_text(encoding="utf-8")).get("cookies", [])
        await session.load_cookies(restore_sid, [])
        assert saved_cookies is not None
        await session.load_local_storage(
            restore_sid,
            keys=TARGET_LS_KEYS,
            origins=["http://127.0.0.1:5173"],
            reload_after=False,
            from_disk=True,
        )
        restored_ls = await session.dump_local_storage(restore_sid, keys=TARGET_LS_KEYS, persist=False)
        assert set(restored_ls.get("http://127.0.0.1:5173", {}).keys()).issubset({"access_token", "tenant_id"})

        await asyncio.sleep(3)
        # await session.clear_memory_session(restore_sid)
    finally:
        await session.close()


async def test_execute_required_selector_failed_returns_direct(tmp_path: Path) -> None:
    """验证 required=True 缺失元素时，flow_tool 返回 RETURNED_DIRECT 与错误信息"""
    session = PlaywrightBrowserSession(headless=False, channel="chromium")
    engine = FlowExecutionEngine(browser=session)
    flow = parse_flow_config(
        {
            "flow_name": "missing_required_element_flow",
            "version": "1.0.0",
            "description": "校验必填元素缺失返回",
            "session_persistence": {
                "storage_dir": str(tmp_path / "cookies_err"),
                "default_domain_allowlist": ["127.0.0.1"],
                "cookie_ttl_seconds": 3600,
                "atomic_write": True,
            },
            "nodes": [
                {
                    "node_id": "n_check_missing",
                    "node_name": "检查不存在的必填节点",
                    "url": "http://127.0.0.1:5173",
                    "extract_rules": {
                        "must_exist": {
                            "selectors": ["#not-found"],
                            "attr": "text",
                            "required": True,
                        }
                    },
                    "continue_on_success": True,
                }
            ],
        }
    )
    sid = uuid_str()

    try:
        await session.start()
        result = await engine.execute(flow=flow, session_id=sid, clear_memory_on_finish=True)
        assert result["status"] == FlowStatus.RETURNED_DIRECT.value
        assert result["stopped_at_node"] == "n_check_missing"
        assert "rule_extract_failed:must_exist" in result["error"]
    finally:
        await session.close()
