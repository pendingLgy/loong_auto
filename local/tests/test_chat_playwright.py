from __future__ import annotations

import asyncio

import pytest

from loong_contracts.utils.uuid_util import uuid_str
from loong_local.tools.web_auto.auto_model import CookieRecord, FieldRule, FillRule, ClickActionRule
from loong_local.tools.web_auto.playwright_browser import PlaywrightBrowserSession



@pytest.mark.asyncio
async def test_real_chromium_lifecycle_cookies_and_extraction() -> None:
    """真实启动 Chromium 验证导航、Cookie 注入/导出、规则提取、内存清理与关闭"""
    session = PlaywrightBrowserSession(headless=False, channel="chromium")
    sid = uuid_str()

    try:
        await session.start()

        await session.navigate(sid, f"http://127.0.0.1:5173")


        # 2. 真实 DOM 规则提取（含降级选择器、属性、变换与可选字段）
        extracted = await session.extract_by_rules(
            sid,
            {
                "password_input": FieldRule(
                    selectors=["input[type='password']:visible", "input[type='password']"],
                    attr="value",
                    required=False,
                ),
            },
            state_vars={},
        )

        # 3. 对定位到的密码框填入 xxxxx（走独立的写入端口，避免把明文写进 extracted/vars）
        fill_result = await session.fill_by_rules(
            sid,
            {
                "password": FillRule(
                    selectors=["input[type='password']:visible", "input[type='password']"],
                    value="feEVnpc9LrPfEWjswTzXz3FAaPKLWwZqrp08aLlvF10",
                    clear_first=True,
                    required=False,
                    secret=True,
                ),
            },
            state_vars=extracted,
        )

        test_security_resp = await session.click_and_expect_response(
            sid,
            ClickActionRule(
                selectors=[
                    "button[type='button']",
                ],
                url_pattern="/api/health/security_token",  # 换成你 5173 后端实际请求的接口路径
                method="GET",
                timeout_ms=10000,
                parse_json=True,
                required=True,
            ),
            state_vars={},
        )

        save_security_resp = await session.click_and_expect_response(
            sid,
            ClickActionRule(
                selectors=[
                    "button[type='submit']",
                ],
                url_pattern="/api/health/security_token",  # 换成你 5173 后端实际请求的接口路径
                method="GET",
                timeout_ms=10000,
                parse_json=True,
                required=True,
            ),
            state_vars={},
        )


        login_form_input_resp = await session.fill_by_rules(
            sid,
            {
                "username": FillRule(
                    selectors=["input[autocomplete='username']:visible", "input[autocomplete='username']"],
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
            }
            ,
            state_vars={},
        )

        do_login_resp = await session.click_and_expect_response(
            sid,
            ClickActionRule(
                selectors=[
                    "button[type='submit']:has-text('登录')",
                ],
                url_pattern="/api/cloud/common/api/auth/login",  # 换成你 5173 后端实际请求的接口路径
                method="POST",
                timeout_ms=10000,
                parse_json=True,
                required=True,
            ),
            state_vars={},
        )

        # 仅本地观察窗口；CI 中通过 -m "not e2e" 跳过
        await asyncio.sleep(10)

        # 4. 清理内存槽位（保留常驻上下文引用语义）
        await session.clear_memory_session(sid)
        assert sid not in session._slots

        # 5. required=True 缺失元素时抛错
        with pytest.raises(RuntimeError, match="rule_extract_failed:must_exist"):
            await session.extract_by_rules(
                sid,
                {"must_exist": FieldRule(selectors=["#not-found"], attr="text", required=True)},
                state_vars={},
            )
    finally:
        await session.close()
