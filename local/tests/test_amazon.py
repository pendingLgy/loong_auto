import asyncio
import os
from pathlib import Path

from loong_contracts.utils.uuid_util import uuid_str
from loong_local.tools.web_auto.auto_model import FlowConfig, SessionPersistenceConfig, \
    FlowSpeedConfig, FlowNodeConfig, FailurePolicy, FailureStrategy, CookiePolicy, \
    LocalStoragePolicy, ClickActionRule, FillRule
from loong_local.tools.web_auto.flow_tool import FlowExecutionEngine, parse_flow_config
from loong_local.tools.web_auto.playwright_browser import PlaywrightBrowserSession


async def test_execute_amazon_login() -> None:
    """执行 Amazon 登录流程，命中人机验证时保留现场并打印截图信息"""
    amazon_email = os.getenv("AMAZON_JP_EMAIL", "amzinglgy@gmail.com")
    amazon_password = os.getenv("AMAZON_JP_PASSWORD", "sinA01234.")

    tmp_path = Path(f"F:\\workspace\\code\\python\\loong_auto\\local\\.demo_session_cookies")

    login_flow = FlowConfig(
        flow_name="amazon_jp_login_flow",
        version="1.0.0",
        description="打开 Amazon JP 并执行账号密码登录，遇人机验证停止并截图",
        web_url="https://www.amazon.co.jp",
        session_persistence=SessionPersistenceConfig(
            storage_dir="./session_cookies",
            default_domain_allowlist=[".amazon.co.jp", "www.amazon.co.jp"],
            cookie_ttl_seconds=3600,
            atomic_write=True,
        ),
        speed=FlowSpeedConfig(
            speed=1.0,
            action_delay_ms=1000,
            after_delay_ms=5000,
        ),
        nodes=[
            FlowNodeConfig(
                node_id="n_open_amazon",
                node_name="打开页面",
                url="https://www.amazon.co.jp",
                reload=False,
                continue_on_success=True,
                on_failure=FailurePolicy(
                    strategy=FailureStrategy.RETURN_DIRECT,
                    retry_count=0,
                ),
                cookies=CookiePolicy(load=False, save=False),
                local_storage=LocalStoragePolicy(load=False, save=False, reload_after=False),
            ),
            FlowNodeConfig(
                node_id="click_account_login",
                node_name="点击登录入口",
                click_action=ClickActionRule(
                    selectors=[
                        "#nav-link-accountList",
                        "#nav-link-accountList-nav-line-1",
                        ".nav-line-1-container",
                    ],
                    hover_first=True,
                    url_pattern=None,
                    method=None,
                    timeout_ms=10000,
                    parse_json=True,
                    required=True,
                    response_var=None,
                    parent_click_selectors=None,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="fill_login_email",
                node_name="填充登录账号",
                fill_rules={
                    "email": FillRule(
                        selectors=[
                            "#ap_email_login",
                            "input[name='email'][type='text']",
                            "input.a-input-text[inputmode='email']",
                        ],
                        value="{email}",
                        clear_first=True,
                        required=True,
                        secret=False,
                    )
                },
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="click_continue",
                node_name="点击继续",
                click_action=ClickActionRule(
                    selectors=[
                        "#continue input[type='submit']",
                        "input[aria-labelledby='continue-announce']",
                        "#continue-announce",
                        "span.a-button-text:text-is('继续')",
                    ],
                    hover_first=False,
                    timeout_ms=10000,
                    required=True,
                ),
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="fill_login_password",
                node_name="填充登录密码",
                fill_rules={
                    "password": FillRule(
                        selectors=[
                            "#ap_password",
                            "input[name='password'][type='password']",
                            "input.a-input-text.auth-required-field[type='password']",
                        ],
                        value="{password}",
                        clear_first=True,
                        required=True,
                        secret=True,
                    )
                },
                continue_on_success=True,
            ),
            FlowNodeConfig(
                node_id="click_sign_in_submit",
                node_name="点击登录提交",
                click_action=ClickActionRule(
                    selectors=[
                        "#signInSubmit",
                        "input.a-button-input[aria-labelledby='auth-signin-button-announce']",
                        "#auth-signin-button-announce",
                    ],
                    hover_first=False,
                    timeout_ms=10000,
                    required=True,
                ),
                continue_on_success=True,
                cookies=CookiePolicy(
                    load=False,
                    save=True,
                    domains=[".amazon.co.jp", "www.amazon.co.jp"],
                    names=[],
                    require_present=[],
                    on_missing="return_direct",
                ),
            ),
        ],
    )

    session = PlaywrightBrowserSession(
        headless=False,
        channel="chromium",
        storage_ttl_seconds=3600,
        atomic_write=True,
    )

    engine = FlowExecutionEngine(browser=session)
    sid = uuid_str()

    try:
        await session.start()

        result = await engine.execute(
            flow=login_flow,
            session_id=sid,
            initial_vars={
                "email": amazon_email,
                "password": amazon_password,
            },
            clear_memory_on_finish=True,
            challenge_screenshot_dir=f"{tmp_path}/challenge_screenshots",
            include_challenge_screenshot_base64=False,
        )

        if result.get("status") == "challenge_blocked":
            screenshot = result.get("screenshot") or {}
            print(
                f"blocked at {result.get('stopped_at_node')}, "
                f"challenge={result.get('challenge')}, "
                f"screenshot_path={screenshot.get('path')}"
            )
            # 触发人机验证时保留窗口一会儿，便于人工排查或接管
            await asyncio.sleep(5)
        else:
            print(f"{result}")
            await asyncio.sleep(5)

    finally:
        await session.close()
