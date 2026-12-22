from __future__ import annotations

import asyncio
import json
from pathlib import Path
from pickle import FALSE
from typing import Any, Dict

import pytest
import pytest_asyncio

from loong_contracts.utils.uuid_util import uuid_str
from loong_local.tools.web_auto.auto_model import FlowStatus, LocalStoragePolicy, CookiePolicy, \
    ClickActionRule, FlowNodeConfig, FillRule, SessionPersistenceConfig, FieldRule, FlowConfig, \
    AgentResumePayload
from loong_local.tools.web_auto.flow_tool import FlowExecutionEngine, \
    SessionCookieStore
from loong_local.tools.web_auto.playwright_browser import PlaywrightBrowserSession

TARGET_LS_KEYS = ["loong.web.auth","loong.web.server-config"]
tmp_path  = Path(f"F:\\workspace\\code\\python\\loong_auto\\local\\.demo_session_cookies")
SESSION_ID = "loong-test-xxxx"


def init_Login_flow(storage_dir:str) -> FlowConfig:
    return FlowConfig(
        flow_name="security_token_and_login_flow",
        version="1.0.0",
        description="使用 flow_tool + PlaywrightBrowserSession 完成安全密钥校验、登录与凭证持久化",
        web_url="http://127.0.0.1:5173",
        session_persistence=SessionPersistenceConfig(
            storage_dir=storage_dir,
            default_domain_allowlist=["127.0.0.1"],
            cookie_ttl_seconds=3600,
            atomic_write=True,
        ),
        nodes=[
            FlowNodeConfig(
                node_id="n_open_and_detect_password",
                node_name="打开页面并探测密码框",
                url="http://127.0.0.1:5173",
                extract_rules={
                    "password_input": FieldRule(
                        selectors=["input[type='password']:visible", "input[type='password']"],
                        attr="value",
                        required=False,
                    )
                },
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="n_fill_security_key",
                node_name="填入安全密钥",
                fill_rules={
                    "password": FillRule(
                        selectors=["input[type='password']:visible", "input[type='password']"],
                        value="feEVnpc9LrPfEWjswTzXz3FAaPKLWwZqrp08aLlvF10",
                        clear_first=True,
                        required=False,
                        secret=True,
                    )
                },
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="n_test_security_token",
                node_name="测试安全密钥接口",
                click_action=ClickActionRule(
                    selectors=["button[type='button']"],
                    url_pattern="/api/health/security_token",
                    method="GET",
                    timeout_ms=10000,
                    parse_json=True,
                    required=True,
                    response_var="test_security_resp",
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="n_save_security_token",
                node_name="保存安全密钥并监听接口",
                click_action=ClickActionRule(
                    selectors=["button[type='submit']"],
                    url_pattern="/api/health/security_token",
                    method="GET",
                    timeout_ms=10000,
                    parse_json=True,
                    required=True,
                    response_var="save_security_resp",
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="n_fill_login_form",
                node_name="填写登录账号与密码",
                fill_rules={
                    "username": FillRule(
                        selectors=["input[autocomplete='username']:visible",
                                   "input[autocomplete='username']"],
                        value="longgy",
                        clear_first=True,
                        required=False,
                        secret=True,
                    ),
                    "password": FillRule(
                        selectors=["input[type='password']:visible", "input[type='password']"],
                        value="123456789",
                        clear_first=True,
                        required=False,
                        secret=True,
                    ),
                },
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="n_do_login",
                node_name="提交登录、监听响应并保存 Cookies 与指定 localStorage",
                click_action=ClickActionRule(
                    selectors=["button[type='submit']:has-text('登录')"],
                    url_pattern="/api/cloud/common/api/auth/login",
                    method="POST",
                    timeout_ms=10000,
                    parse_json=True,
                    required=True,
                    response_var="do_login_resp",
                ),
                cookies=CookiePolicy(
                    save=True,
                    domains=["127.0.0.1"],
                ),
                local_storage=LocalStoragePolicy(
                    save=True,
                    origins=["http://127.0.0.1:5173"],
                    keys=TARGET_LS_KEYS,
                ),
                continue_on_success=False,
            ),
        ],
    )


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def init_cookies_localstorage():

    storage_dir = tmp_path

    security_token_and_login_flow = init_Login_flow(str(storage_dir))

    sid = SESSION_ID
    session = PlaywrightBrowserSession(
        headless=True,
        channel="chromium",
        storage_dir=str(storage_dir),
        storage_ttl_seconds=3600,
        atomic_write=True,
    )
    engine = FlowExecutionEngine(browser=session)

    try:
        await session.start()

        result = await engine.execute(
            flow=security_token_and_login_flow,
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

    finally:
        await session.close()

    return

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

    flow = init_Login_flow(str(storage_dir))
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

        await asyncio.sleep(5)

        await session.clear_memory_session(restore_sid)
        await session.delete_session_storage(restore_sid)
        await session.clear_memory_session(sid)
        await session.delete_session_storage(sid)
    finally:
        await session.close()


async def test_execute_chat_for_exist_cookies_localstorage(init_cookies_localstorage) -> None:
    """复用缓存，实现聊天"""

    storage_dir = tmp_path

    chat_flow = FlowConfig(
        flow_name="security_token_and_login_flow",
        version="1.0.0",
        description="使用 flow_tool + PlaywrightBrowserSession 完成安全密钥校验、登录与凭证持久化",
        web_url="http://127.0.0.1:5173",
        session_persistence=SessionPersistenceConfig(
            storage_dir=str(storage_dir),
            default_domain_allowlist=["127.0.0.1"],
            cookie_ttl_seconds=3600,
            atomic_write=True,
        ),
        nodes=[
            FlowNodeConfig(
                node_id="n_open_and_detect_password",
                node_name="打开页面",
                url="http://127.0.0.1:5173",
                continue_on_success=True,
                cookies=CookiePolicy(load=True),
                local_storage=LocalStoragePolicy(load=True, reload_after=True),
            ),
            FlowNodeConfig(
                node_id="n_select_workspace",
                node_name="选择工作区",
                click_action=ClickActionRule(
                    selectors=[
                        "button[type='button']:has-text('选择工作区')",
                        "button[type='button']",
                    ],
                    url_pattern=None,
                    parse_json=False,
                    required=True,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="n_select_workspace_test",
                node_name="选择test工作区",
                click_action=ClickActionRule(
                    selectors=[
                        "button[type='button']:has-text('test')",
                        "button[type='button']",
                    ],
                    url_pattern=None,
                    parse_json=False,
                    required=True,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="n_select_permission",
                node_name="选择权限",
                click_action=ClickActionRule(
                    selectors=[
                        "button[type='button']:has-text('仅查看')",
                        "button[type='button']",
                    ],
                    url_pattern=None,
                    parse_json=False,
                    required=True,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="n_select_permission_edit",
                node_name="选择编辑权限",
                click_action=ClickActionRule(
                    selectors=[
                        "button[type='button']:has-text('可编辑')",
                        "button[type='button']",
                    ],
                    url_pattern=None,
                    parse_json=False,
                    required=True,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="n_select_provider",
                node_name="选择供应商",
                click_action=ClickActionRule(
                    selectors=[
                        "button[type='button']:has-text('供应商/模型')",
                        "button[type='button']",
                    ],
                    url_pattern=None,
                    parse_json=False,
                    required=True,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="n_select_provider_deepseek",
                node_name="选择模型",
                click_action=ClickActionRule(
                    selectors=[
                        "button[type='button']:has-text('deepseek-flash')",
                        "button[type='button']",
                    ],
                    hover_first=True,
                    url_pattern=None,
                    parse_json=False,
                    required=True,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="n_select_provider_deepseek_thinking",
                node_name="选择思考",
                click_action=ClickActionRule(
                    selectors=[
                        "div.absolute.left-full button[type='button']:has-text('low')",
                    ],
                    parent_click_selectors=[
                        "button[type='button']:not([title]):has-text('deepseek-flash')",
                    ],
                    url_pattern=None,
                    parse_json=False,
                    required=True,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="n_input_prompt",
                node_name="输入提示词",
                fill_rules={
                    "password": FillRule(
                        selectors=["div[contenteditable='true']:visible",
                                   "[contenteditable='true']"],
                        value="你好呀",
                        clear_first=True,
                        required=False,
                        secret=False,
                    )
                },
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="n_submit_prompt",
                node_name="发送消息",
                click_action=ClickActionRule(
                    selectors=[
                        "button[title='发送']:visible",
                        "button[title='发送']",
                    ],
                    url_pattern="/api/cloud/session/*/message",
                    parse_json=False,
                    required=True,
                ),
                continue_on_success=True,
            ),
        ],
    )

    session = PlaywrightBrowserSession(
        headless=False,
        channel="chromium",
        storage_dir=str(storage_dir),
        storage_ttl_seconds=3600,
        atomic_write=True,
    )

    engine = FlowExecutionEngine(browser=session)
    sid = SESSION_ID

    try:
        await session.start()

        result = await engine.execute(
            flow=chat_flow,
            session_id=sid,
            clear_memory_on_finish=True,
        )

        print(f"{result}")
        await asyncio.sleep(5)

    finally:
        await session.close()

async def test_execute_create_workspace(init_cookies_localstorage) -> None:
    """复用缓存，实现聊天"""

    storage_dir = tmp_path

    create_workspace_flow = FlowConfig(
        flow_name="create_workspace_flow",
        version="1.0.0",
        description="创建工作区、选择目录、手动修改工作区路径并提交保存",
        web_url="http://127.0.0.1:5173",
        session_persistence=SessionPersistenceConfig(
            storage_dir=str(storage_dir),
            default_domain_allowlist=["127.0.0.1"],
            cookie_ttl_seconds=3600,
            atomic_write=True,
        ),
        nodes=[
            FlowNodeConfig(
                node_id="n_open_and_detect_password",
                node_name="打开页面",
                url="http://127.0.0.1:5173",
                continue_on_success=True,
                cookies=CookiePolicy(load=True),
                local_storage=LocalStoragePolicy(load=True, reload_after=True),
            ),
            FlowNodeConfig(
                node_id="open_create_workspace",
                node_name="点击新建工作区按钮",
                click_action=ClickActionRule(
                    selectors=[
                        "button[aria-label='新建工作区']",
                        "button[title='新建工作区']",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="fill_workspace_name",
                node_name="输入工作区名称",
                fill_rules={
                    "workspace_name": FillRule(
                        selectors=[
                            "#workspace-name",
                            "input[placeholder='输入工作区名称']",
                        ],
                        value="xxxx",
                        clear_first=True,
                        required=True,
                    )
                },
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="open_workspace_picker",
                node_name="点击选择工作区",
                click_action=ClickActionRule(
                    selectors=[
                        "div.flex.items-start.justify-between.gap-3 > button[type='button']:has-text('选择工作区')",
                        "button:text-is('选择工作区')",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="select_drive_h",
                node_name="选择H盘",
                click_action=ClickActionRule(
                    selectors=[
                        "button:has-text('H:\\\\')",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="confirm_current_dir",
                node_name="确认工作目录",
                click_action=ClickActionRule(
                    selectors=[
                        "button:has-text('选择当前目录')",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="trigger_edit_workspace_path",
                node_name="触发编辑工作目录",
                click_action=ClickActionRule(
                    selectors=[
                        "[role='dialog'] button:text-is('编辑')",
                        "div[role='dialog'] button:has-text('编辑')",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="edit_workspace_path",
                node_name="修改工作目录",
                fill_rules={
                    "workspace_path": FillRule(
                        selectors=[
                            "input[aria-label='工作区路径']",
                        ],
                        value=r"C:\Users\loong\Desktop\web_auto",
                        clear_first=True,
                        required=True,
                    )
                },
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="save_workspace_path",
                node_name="保存工作目录修改",
                click_action=ClickActionRule(
                    selectors=[
                        "input[aria-label='工作区路径'] ~ div button:text-is('保存')",
                        "div:has(> input[aria-label='工作区路径']) button:text-is('保存')",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="submit_workspace",
                node_name="提交保存工作区",
                click_action=ClickActionRule(
                    selectors=[
                        "footer button:text-is('保存')",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
        ],
    )
    session = PlaywrightBrowserSession(
        headless=False,
        channel="chromium",
        storage_dir=str(storage_dir),
        storage_ttl_seconds=3600,
        atomic_write=True,
    )

    engine = FlowExecutionEngine(browser=session)
    sid = SESSION_ID

    try:
        await session.start()

        result = await engine.execute(
            flow=create_workspace_flow,
            session_id=sid,
            clear_memory_on_finish=True,
        )

        print(f"{result}")
        await asyncio.sleep(5)

    finally:
        await session.close()

async def test_execute_resume_create_workspace(init_cookies_localstorage) -> None:
    """复用缓存，先在指定节点返回并写入 checkpoint，再通过 resume_token 恢复执行剩余节点"""

    storage_dir = tmp_path
    persistence_cfg = SessionPersistenceConfig(
        storage_dir=str(storage_dir),
        default_domain_allowlist=["127.0.0.1"],
        cookie_ttl_seconds=3600,
        atomic_write=True,
    )

    create_workspace_flow = FlowConfig(
        flow_name="create_workspace_flow",
        version="1.0.0",
        description="创建工作区、选择目录、手动修改工作区路径并提交保存",
        web_url="http://127.0.0.1:5173",
        session_persistence=persistence_cfg,
        nodes=[
            FlowNodeConfig(
                node_id="n_open_and_detect_password",
                node_name="打开页面",
                url="http://127.0.0.1:5173",
                continue_on_success=True,
                cookies=CookiePolicy(load=True),
                local_storage=LocalStoragePolicy(load=True, reload_after=True),
            ),
            FlowNodeConfig(
                node_id="open_create_workspace",
                node_name="点击新建工作区按钮",
                click_action=ClickActionRule(
                    selectors=[
                        "button[aria-label='新建工作区']",
                        "button[title='新建工作区']",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="fill_workspace_name",
                node_name="输入工作区名称",
                fill_rules={
                    "workspace_name": FillRule(
                        selectors=[
                            "#workspace-name",
                            "input[placeholder='输入工作区名称']",
                        ],
                        value="sss",
                        clear_first=True,
                        required=True,
                    )
                },
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="open_workspace_picker",
                node_name="点击选择工作区",
                click_action=ClickActionRule(
                    selectors=[
                        "div.flex.items-start.justify-between.gap-3 > button[type='button']:has-text('选择工作区')",
                        "button:text-is('选择工作区')",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="select_drive_h",
                node_name="选择H盘",
                click_action=ClickActionRule(
                    selectors=[
                        "button:has-text('H:\\\\')",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="confirm_current_dir",
                node_name="确认工作目录",
                click_action=ClickActionRule(
                    selectors=[
                        "button:has-text('选择当前目录')",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="trigger_edit_workspace_path",
                node_name="触发编辑工作目录",
                click_action=ClickActionRule(
                    selectors=[
                        "[role='dialog'] button:text-is('编辑')",
                        "div[role='dialog'] button:has-text('编辑')",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="edit_workspace_path",
                node_name="修改工作目录",
                fill_rules={
                    "workspace_path": FillRule(
                        selectors=[
                            "input[aria-label='工作区路径']",
                        ],
                        value=r"C:\Users\loong\Desktop\web_auto",
                        clear_first=True,
                        required=True,
                    )
                },
                # 在此节点返回并生成 resume_token，外部介入后再恢复
                continue_on_success=False,
            ),
            FlowNodeConfig(
                node_id="save_workspace_path",
                node_name="保存工作目录修改",
                click_action=ClickActionRule(
                    selectors=[
                        "input[aria-label='工作区路径'] ~ div button:text-is('保存')",
                        "div:has(> input[aria-label='工作区路径']) button:text-is('保存')",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="submit_workspace",
                node_name="提交保存工作区",
                click_action=ClickActionRule(
                    selectors=[
                        "footer button:text-is('保存')",
                    ],
                    required=True,
                    timeout_ms=10000,
                ),
                continue_on_success=True,
            ),
        ],
    )

    session = PlaywrightBrowserSession(
        headless=False,
        channel="chromium",
        storage_dir=str(storage_dir),
        storage_ttl_seconds=3600,
        atomic_write=True,
    )

    engine = FlowExecutionEngine(browser=session)
    sid = SESSION_ID

    try:
        await session.start()

        # 1. 首次执行：在 edit_workspace_path 返回并保留内存 checkpoint 与浏览器槽位
        first_result = await engine.execute(
            flow=create_workspace_flow,
            session_id=sid,
            clear_memory_on_finish=False,
        )
        print(f"\nfirst_result:\n{json.dumps(first_result,ensure_ascii=False)}")
        assert first_result["status"] == "returned_direct"
        resume_token = first_result["resume_token"]
        assert resume_token

        # 模拟外部检查/处理
        await asyncio.sleep(1)

        # 2. 恢复执行：传同一 flow + resume_token，跳过重复 finalize，从 save_workspace_path 继续
        resume_result = await engine.execute(
            flow=create_workspace_flow,
            session_id=sid,
            resume=AgentResumePayload(resume_token=resume_token, data={}),
            clear_memory_on_finish=True,
        )
        print(f"\nresume_result\n{json.dumps(resume_result,ensure_ascii=False)}")
        assert resume_result["status"] == "completed"
        await asyncio.sleep(5)

    finally:
        await session.close()
