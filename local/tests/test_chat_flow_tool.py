from __future__ import annotations

import asyncio

import pytest

from loong_contracts.utils.uuid_util import uuid_str
from loong_local.tools.web_auto.auto_model import FlowStatus
from loong_local.tools.web_auto.flow_tool import FlowExecutionEngine, parse_flow_config
from loong_local.tools.web_auto.playwright_browser import PlaywrightBrowserSession


def _build_auth_flow_config(storage_dir: str):
    return parse_flow_config(
        {
            "flow_name": "security_token_and_login_flow",
            "version": "1.0.0",
            "description": "使用 flow_tool + PlaywrightBrowserSession 完成安全密钥校验与登录流程",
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
                    "node_name": "提交登录并监听响应",
                    "click_action": {
                        "selectors": ["button[type='submit']:has-text('登录')"],
                        "url_pattern": "/api/cloud/common/api/auth/login",
                        "method": "POST",
                        "timeout_ms": 10000,
                        "parse_json": True,
                        "required": True,
                        "response_var": "do_login_resp",
                    },
                    "continue_on_success": False,
                },
            ],
        }
    )


async def test_flow_tool_real_chromium_security_and_login(tmp_path) -> None:
    """通过 FlowExecutionEngine + PlaywrightBrowserSession 跑通安全密钥配置与登录监听"""
    session = PlaywrightBrowserSession(headless=False, channel="chromium")
    engine = FlowExecutionEngine(browser=session)
    flow = _build_auth_flow_config(str(tmp_path / "cookies"))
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

        # 仅本地观察窗口；CI 中通过 -m "not e2e" 跳过
        await asyncio.sleep(10)
        assert sid not in session._slots
    finally:
        await session.close()


async def test_flow_tool_real_chromium_required_selector_failed(tmp_path) -> None:
    """验证 required=True 缺失元素时，flow_tool 正确抛出 rule_extract_failed"""
    session = PlaywrightBrowserSession(headless=False, channel="chromium")
    engine = FlowExecutionEngine(browser=session)
    flow = parse_flow_config(
        {
            "flow_name": "missing_required_element_flow",
            "version": "1.0.0",
            "description": "校验必填元素缺失异常",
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
