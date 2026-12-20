from __future__ import annotations

import json
import time
from pathlib import Path
from typing import List, Dict, Any

import pytest

from loong_local.tools.web_auto.auto_model import AgentResumePayload, CookieRecord, FlowStatus
from loong_local.tools.web_auto.flow_tool import FlowExecutionEngine, MockBrowserSession, \
    SessionCookieStore, \
    parse_flow_config


def test_parse_flow_config_normalizes_url_rules_and_prompt() -> None:
    """验证 parse_flow_config 对节点级 url、简写/降级规则与空白提示词的归一化"""
    flow = parse_flow_config(
        {
            "flow_name": "url_norm_flow",
            "version": 2,
            "description": "节点 URL 归一化测试",
            "nodes": [
                {
                    "node_id": "n1",
                    "node_name": "详情页",
                    "url": "  https://example.internal/orders/{order_id}  ",
                    "extract_rules": {
                        "id": {"selector": "#id", "required": True},
                        "fallback_id": {"selectors": ["[data-id]", "#fallback"],
                                        "transform": "trim"},
                        "note": ".note",
                    },
                    "extract_prompt": "   ",
                    "continue_on_success": True,
                    "on_failure": {"strategy": "retry", "retry_count": 2},
                    "cookies": {"load": True, "save": False, "require_present": ["sid"]},
                }
            ],
        }
    )

    assert flow.version == "2"
    n1 = flow.nodes[0]
    assert n1.url == "https://example.internal/orders/{order_id}"
    assert n1.extract_prompt is None
    assert n1.extract_rules is not None
    assert n1.extract_rules["id"].selectors == ["#id"]
    assert n1.extract_rules["fallback_id"].selectors == ["[data-id]", "#fallback"]
    assert n1.extract_rules["note"].selectors == [".note"]


async def test_session_cookie_store_save_merge_load_and_ttl(tmp_path: Path) -> None:
    """验证 SessionCookieStore.save_merge 与 load 的合并覆盖、过滤与 TTL 行为"""
    flow = parse_flow_config(
        {
            "flow_name": "cookie_store_flow",
            "version": "2.3.0",
            "description": "cookie 测试",
            "session_persistence": {
                "storage_dir": str(tmp_path),
                "default_domain_allowlist": ["example.internal"],
                "cookie_ttl_seconds": 3600,
                "atomic_write": True,
            },
            "nodes": [],
        }
    )
    store = SessionCookieStore(flow.session_persistence)
    session_id = "ops:cookie_slot"

    meta1 = await store.save_merge(
        session_id=session_id,
        incoming=[
            CookieRecord(name="sid", value="v1", domain="example.internal"),
            CookieRecord(name="tracker", value="t1", domain="ads.external"),
        ],
        domains=["example.internal"],
        names=["sid"],
    )
    assert meta1["cookie_count"] == 1

    meta2 = await store.save_merge(
        session_id=session_id,
        incoming=[CookieRecord(name="sid", value="v2", domain="example.internal")],
        domains=["example.internal"],
        names=["sid"],
    )
    assert meta2["cookie_count"] == 1

    loaded = await store.load(session_id=session_id, domains=["example.internal"])
    assert len(loaded) == 1
    assert loaded[0].value == "v2"

    cookie_file = tmp_path / "ops_cookie_slot" / "cookies.json"
    payload = json.loads(cookie_file.read_text(encoding="utf-8"))
    payload["saved_at"] = time.time() - 7200
    cookie_file.write_text(json.dumps(payload), encoding="utf-8")

    assert await store.load(session_id=session_id, domains=["example.internal"]) == []
    assert await store.load(session_id="ops:missing_session") == []


async def test_execute_multi_url_suspend_resume_no_renavigate_and_cleanup(tmp_path: Path) -> None:
    """验证节点级 URL 渲染、遇提示词挂起、续跑不重复导航、Cookie 落盘与终态内存清理"""
    session_id = "ops:multi_url_01"
    cookie_dir = tmp_path / "cookies"
    flow = parse_flow_config(
        {
            "flow_name": "multi_url_flow",
            "version": "2.3.0",
            "description": "多 URL 挂起续跑测试",
            "session_persistence": {
                "storage_dir": str(cookie_dir),
                "default_domain_allowlist": ["example.internal"],
                "cookie_ttl_seconds": 3600,
                "atomic_write": True,
            },
            "nodes": [
                {
                    "node_id": "n_login",
                    "node_name": "登录页",
                    "url": "https://example.internal/login",
                    "extract_prompt": "完成登录",
                    "continue_on_success": True,
                    "cookies": {"load": False, "save": True, "domains": ["example.internal"],
                                "require_present": ["sid"]},
                },
                {
                    "node_id": "n_detail",
                    "node_name": "订单详情",
                    "url": "https://example.internal/orders/{order_id}",
                    "extract_rules": {"status": ".order-status"},
                    "extract_prompt": None,
                    "continue_on_success": True,
                    "cookies": {"load": True, "save": False, "require_present": ["sid"]},
                },
                {
                    "node_id": "n_audit",
                    "node_name": "风控审计",
                    "url": "https://example.internal/audit?order_id={order_id}",
                    "extract_prompt": "输出风险结论",
                    "continue_on_success": False,
                    "cookies": {"load": True, "save": False, "require_present": ["sid"]},
                },
            ],
        }
    )

    browser = MockBrowserSession()
    engine = FlowExecutionEngine(browser=browser)

    step1 = await engine.execute(flow=flow, session_id=session_id,
                                 initial_vars={"order_id": "5001"})
    assert step1["status"] == FlowStatus.AWAITING_AGENT.value
    assert step1["node_id"] == "n_login"
    assert step1["url"] == "https://example.internal/login"
    assert "memory_cleanup" not in step1

    # 模拟外部 Agent 完成登录并回传
    browser._cookies[session_id] = [
        CookieRecord(name="sid", value="ok_sid", domain="example.internal")]
    step2 = await engine.execute(
        flow=flow,
        session_id=session_id,
        resume=AgentResumePayload(resume_token=step1["resume_token"], data={"logged_in": True}),
    )
    assert step2["status"] == FlowStatus.AWAITING_AGENT.value
    assert step2["node_id"] == "n_audit"
    assert step2["url"] == "https://example.internal/audit?order_id=5001"
    # 续跑 n_login 时不应重复 navigate，随后依次访问 n_detail 与 n_audit
    assert browser.navigated_urls[session_id] == [
        "https://example.internal/login",
        "https://example.internal/orders/5001",
        "https://example.internal/audit?order_id=5001",
    ]

    step3 = await engine.execute(
        flow=flow,
        session_id=session_id,
        resume=AgentResumePayload(resume_token=step2["resume_token"], data={"risk": "low"}),
        clear_memory_on_finish=True,
        purge_persisted_cookies=False,
    )
    assert step3["status"] == FlowStatus.RETURNED_DIRECT.value
    assert step3["vars"]["risk"] == "low"
    assert step3["memory_cleanup"]["cleared_store_cache"] is True
    assert step3["memory_cleanup"]["purged_persisted_cookies"] is False
    # 续跑 n_audit 时未再次触发 navigate
    assert browser.navigated_urls[session_id] == [
        "https://example.internal/login",
        "https://example.internal/orders/5001",
        "https://example.internal/audit?order_id=5001",
    ]
    assert (cookie_dir / "ops_multi_url_01" / "cookies.json").exists()


@pytest.mark.asyncio
async def test_execute_missing_url_var_and_explicit_cleanup(tmp_path: Path) -> None:
    """验证 URL 模板缺变量触发失败门禁，以及显式 clear_session_memory 与清盘开关"""
    session_id = "ops:bad_url"
    cookie_dir = tmp_path / "cookies"
    flow = parse_flow_config(
        {
            "flow_name": "bad_url_flow",
            "version": "2.3.0",
            "description": "缺变量测试",
            "session_persistence": {"storage_dir": str(cookie_dir), "cookie_ttl_seconds": 3600},
            "nodes": [
                {
                    "node_id": "n_detail",
                    "node_name": "详情页",
                    "url": "https://example.internal/orders/{order_id}",
                    "continue_on_success": True,
                    "on_failure": {"strategy": "return_direct", "retry_count": 0},
                }
            ],
        }
    )

    store = SessionCookieStore(flow.session_persistence)
    await store.save_merge(
        session_id=session_id,
        incoming=[CookieRecord(name="sid", value="s1", domain="example.internal")],
        domains=["example.internal"],
    )

    browser = MockBrowserSession()
    engine = FlowExecutionEngine(browser=browser)

    res = await engine.execute(
        flow=flow,
        session_id=session_id,
        clear_memory_on_finish=True,
        purge_persisted_cookies=True,
    )
    assert res["status"] == FlowStatus.RETURNED_DIRECT.value
    assert "missing_url_var:order_id" in res["error"]
    assert res["memory_cleanup"]["purged_persisted_cookies"] is True

    cleanup = await engine.clear_session_memory(session_id, purge_persisted_cookies=False)
    assert cleanup["session_id"] == session_id
    assert cleanup["purged_persisted_cookies"] is False



@pytest.mark.asyncio
async def test_execute_rule_node_continue_on_success_false_stops_early(tmp_path: Path) -> None:
    """规则节点 continue_on_success=False 时立即返回 returned_direct，跳过后续节点并触发清理"""
    session_id = "ops:stop_rule"
    cookie_dir = tmp_path / "cookies"
    flow = parse_flow_config(
        {
            "flow_name": "stop_on_rule_flow",
            "version": "2.3.0",
            "description": "规则节点终止测试",
            "session_persistence": {
                "storage_dir": str(cookie_dir),
                "default_domain_allowlist": ["example.internal"],
                "cookie_ttl_seconds": 3600,
                "atomic_write": True,
            },
            "nodes": [
                {
                    "node_id": "n_fetch_only",
                    "node_name": "仅抓取并终止",
                    "url": "https://example.internal/orders/{order_id}",
                    "extract_rules": {"status": ".order-status"},
                    "extract_prompt": None,
                    "continue_on_success": False,
                    "cookies": {
                        "load": False,
                        "save": True,
                        "domains": ["example.internal"],
                        "require_present": ["sid"],
                    },
                },
                {
                    "node_id": "n_should_not_run",
                    "node_name": "不应执行的下游节点",
                    "url": "https://example.internal/audit",
                    "extract_rules": {"audit": ".audit"},
                    "continue_on_success": True,
                },
            ],
        }
    )

    browser = MockBrowserSession()
    browser._cookies[session_id] = [CookieRecord(name="sid", value="sid_stop_ok", domain="example.internal")]
    engine = FlowExecutionEngine(browser=browser)

    result = await engine.execute(
        flow=flow,
        session_id=session_id,
        initial_vars={"order_id": "9001"},
        clear_memory_on_finish=True,
    )

    assert result["status"] == FlowStatus.RETURNED_DIRECT.value
    assert result["stopped_at_node"] == "n_fetch_only"
    assert result["vars"]["status"] == "val_from_.order-status"
    assert [h["node_id"] for h in result["history"]] == ["n_fetch_only"]
    assert result["history"][0]["cookie_saved"]["cookie_count"] == 1
    assert browser.navigated_urls[session_id] == ["https://example.internal/orders/9001"]
    assert result["memory_cleanup"]["cleared_store_cache"] is True
    assert (cookie_dir / "ops_stop_rule" / "cookies.json").exists()


async def test_execute_prompt_node_continue_on_success_false_stops_after_resume(tmp_path: Path) -> None:
    """提示词节点 continue_on_success=False 时先挂起，外部 Agent 续跑完成后终止且不进下一节点"""
    session_id = "ops:stop_after_agent"
    flow = parse_flow_config(
        {
            "flow_name": "stop_after_agent_flow",
            "version": "2.3.0",
            "description": "提示词节点续跑后终止测试",
            "session_persistence": {"storage_dir": str(tmp_path), "cookie_ttl_seconds": 3600},
            "nodes": [
                {
                    "node_id": "n_agent_stop",
                    "node_name": "Agent 复核后终止",
                    "url": "https://example.internal/review",
                    "extract_prompt": "给出最终审批结论",
                    "continue_on_success": False,
                },
                {
                    "node_id": "n_unreachable",
                    "node_name": "不可达节点",
                    "extract_rules": {"x": ".x"},
                    "continue_on_success": True,
                },
            ],
        }
    )

    browser = MockBrowserSession()
    engine = FlowExecutionEngine(browser=browser)

    step1 = await engine.execute(flow=flow, session_id=session_id)
    print(f"\nstep1: {json.dumps(step1,ensure_ascii=False, indent=2)}")
    assert step1["status"] == FlowStatus.AWAITING_AGENT.value
    assert step1["node_id"] == "n_agent_stop"

    step2 = await engine.execute(
        flow=flow,
        session_id=session_id,
        resume=AgentResumePayload(resume_token=step1["resume_token"], data={"decision": "rejected"}),
    )

    print(f"\nstep2: {json.dumps(step1,ensure_ascii=False, indent=2)}")

    assert step2["status"] == FlowStatus.RETURNED_DIRECT.value
    assert step2["stopped_at_node"] == "n_agent_stop"
    assert step2["vars"]["decision"] == "rejected"
    assert [h["node_id"] for h in step2["history"]] == ["n_agent_stop"]



class ChainedBrowserSession(MockBrowserSession):
    """按当前导航 URL 返回动态字段，并记录 extract_by_rules 接收到的 state_vars 快照"""

    def __init__(self) -> None:
        super().__init__()
        self.extracted_state_snapshots: List[tuple[str, Dict[str, Any]]] = []

    async def extract_by_rules(
        self, session_id: str, rules: Dict[str, Any], state_vars: Dict[str, Any]
    ) -> Dict[str, Any]:
        self.extracted_state_snapshots.append((session_id, dict(state_vars)))
        urls = self.navigated_urls.get(session_id, [])
        current_url = urls[-1] if urls else ""

        if current_url.endswith("/search"):
            return {"order_id": "ORD-2026-88", "customer_tier": "vip"}
        if "/orders/ORD-2026-88/detail" in current_url:
            return {"payment_status": "PAID", "amount": "199.00"}
        return await super().extract_by_rules(session_id, rules, state_vars)


@pytest.mark.asyncio
async def test_execute_chaining_previous_step_result_to_next_node(tmp_path: Path) -> None:
    """验证上一步抓取与外部 Agent 回传结果会被传给下一步的 URL 渲染、规则抓取与续跑上下文"""
    session_id = "ops:chain_flow_01"
    flow = parse_flow_config(
        {
            "flow_name": "chained_order_flow",
            "version": "2.3.0",
            "description": "多步结果接力测试",
            "session_persistence": {
                "storage_dir": str(tmp_path / "cookies"),
                "default_domain_allowlist": ["example.internal"],
                "cookie_ttl_seconds": 3600,
                "atomic_write": True,
            },
            "nodes": [
                {
                    "node_id": "n_search",
                    "node_name": "搜索页提取订单号",
                    "url": "https://example.internal/orders/search",
                    "extract_rules": {
                        "order_id": "#order-id",
                        "customer_tier": ".tier",
                    },
                    "extract_prompt": None,
                    "continue_on_success": True,
                },
                {
                    "node_id": "n_detail",
                    "node_name": "使用上一步 order_id 进入详情页抓取",
                    "url": "https://example.internal/orders/{order_id}/detail?tier={customer_tier}",
                    "extract_rules": {
                        "payment_status": ".pay-status",
                        "amount": ".amount",
                    },
                    "extract_prompt": None,
                    "continue_on_success": True,
                },
                {
                    "node_id": "n_agent_check",
                    "node_name": "外部 Agent 结合前两步结果决策",
                    "url": "https://example.internal/orders/{order_id}/review",
                    "extract_prompt": "结合 order_id、customer_tier、payment_status、amount 判断是否放行",
                    "continue_on_success": True,
                },
                {
                    "node_id": "n_confirm",
                    "node_name": "接收 Agent 回传结果并渲染确认页 URL",
                    "url": "https://example.internal/orders/{order_id}/confirm?action={next_action}",
                    "extract_rules": {"receipt_no": "#receipt"},
                    "extract_prompt": None,
                    "continue_on_success": False,
                },
            ],
        }
    )

    browser = ChainedBrowserSession()
    engine = FlowExecutionEngine(browser=browser)

    # 第 1 次执行：跑完 n_search、n_detail，并在 n_agent_check 挂起
    step1 = await engine.execute(flow=flow, session_id=session_id, clear_memory_on_finish=True)
    assert step1["status"] == FlowStatus.AWAITING_AGENT.value
    assert step1["node_id"] == "n_agent_check"
    assert step1["url"] == "https://example.internal/orders/ORD-2026-88/review"
    assert step1["vars"]["order_id"] == "ORD-2026-88"
    assert step1["vars"]["payment_status"] == "PAID"

    # 校验 n_detail 在 extract_by_rules 时已经拿到了 n_search 的结果
    detail_snapshot = browser.extracted_state_snapshots[1][1]
    assert detail_snapshot["order_id"] == "ORD-2026-88"
    assert detail_snapshot["customer_tier"] == "vip"

    # 外部 Agent 回传决策结果，驱动下一步 n_confirm 渲染 URL 并执行
    step2 = await engine.execute(
        flow=flow,
        session_id=session_id,
        resume=AgentResumePayload(
            resume_token=step1["resume_token"],
            data={"next_action": "approve_ship", "risk_score": 12},
        ),
        clear_memory_on_finish=True,
    )

    assert step2["status"] == FlowStatus.RETURNED_DIRECT.value
    assert step2["stopped_at_node"] == "n_confirm"
    assert browser.navigated_urls[session_id][-1] == (
        "https://example.internal/orders/ORD-2026-88/confirm?action=approve_ship"
    )
    assert step2["vars"]["receipt_no"] == "val_from_#receipt"
    assert step2["vars"]["risk_score"] == 12
    assert step2["memory_cleanup"]["cleared_store_cache"] is True
