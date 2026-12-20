# 外部 Agent 协同 Web 自动化工具设计文档（v2.3）

## 1. 设计目标与边界

本版文档收敛了当前完整实现：工具作为**无内置 Agent 的宿主控流执行器**，负责配置归一化、会话级串行锁、节点级 URL 导航与模板渲染、节点级 Cookie 托管、规则抓取与断点挂起/续跑，并在终态自动清理进程内 session 内存。

核心约束：

* **零内置 Agent**：`FlowExecutionEngine` 仅依赖 `BrowserSessionPort`，遇到非空 `extract_prompt` 时落盘检查点并返回 `awaiting_agent` 与 `resume_token`，由外部 Agent 回传 `AgentResumePayload` 后接力。
* **节点级独立 URL 与模板接力**：每个节点支持独立 `url`（含 `{var}` 占位符，使用上一步规则抓取或外部 Agent 回传的 `state_vars` 渲染）；从 `AWAITING_AGENT` 续跑时跳过重复 `navigate`，避免覆盖外部 Agent 停留的页面现场。
* **跨步结果接力**：规则字段与外部 Agent 回传的 `data` 统一合并至 `state_vars`，供后续节点的 URL 渲染、规则抓取与续跑上下文复用。
* **内存态与持久态解耦**：终态（`completed` / `returned_direct` / `failed`）默认清理进程内 session 内存态（锁、检查点、Store 缓存引用、浏览器槽位映射），保留磁盘 `cookies.json`；仅在 `purge_persisted_cookies=True` 时删除磁盘票据。

---

## 2. 模块职责与文件结构

| 文件 | 核心职责 | 关键导出 |
| --- | --- | --- |
| `models.py` | 定义状态枚举、节点/规则/Cookie/持久化配置、外部续跑载荷与浏览器端口协议（含 `navigate`、`clear_memory_session`） | `FailureStrategy`、`FlowStatus`、`FieldRule`、`CookiePolicy`、`FlowNodeConfig`、`FlowConfig`、`CookieRecord`、`AgentResumePayload`、`BrowserSessionPort` |
| `flow_tool.py` | 按 `session_id` 隔离的 Cookie 存储、配置归一化解析、URL 模板渲染、无内置 Agent 续跑引擎、终态内存清理与 `MockBrowserSession` | `SessionCookieStore`、`parse_flow_config`、`FlowExecutionEngine`、`MockBrowserSession` |
| `playwright_browser.py` | 常驻 Playwright 浏览器槽位实现（按 `session_id` 隔离 `BrowserContext`、导航、Cookie 注入/导出、规则抓取与内存清理） | `BrowserSlot`、`PlaywrightBrowserSession` |
| `test_flow_tool.py` | 独立 `pytest` 用例，覆盖归一化、Cookie 合并/TTL、多 URL 挂起续跑、防重刷、`continue_on_success=False`、跨步结果接力与内存清理 | 异步与同步测试函数集 |

---

## 3. 执行时序、接力与清理机制

```text
调用方 / 外部 Agent
  │
  ├── 1. execute(flow, session_id, initial_vars, clear_memory_on_finish=True, purge_persisted_cookies=False)
  │       │
  │       ▼
  │   获取/缓存 SessionCookieStore ──► acquire(session_lock) ──► _execute_locked() ──► finally: release(session_lock)
  │       ├── Pre-Hook: cookies.load == True ──► 加载并校验 require_present
  │       ├── Navigation: node.url 非空 ──► _render_url(url, state_vars) ──► Browser.navigate()
  │       ├── Rule Stage: extract_rules 非空 ──► 抓取并更新 state_vars
  │       ├── Prompt Gate: extract_prompt 非空?
  │       │     ├── 是 ──► 写 _checkpoints（含 url/state_vars/extracted/history）──► 返回 awaiting_agent
  │       │     └── 否 ──► _finalize_node()（cookies.save / continue_on_success）
  │       └── 终态出口（非 awaiting_agent 且 clear_memory_on_finish=True）:
  │             └── clear_session_memory(session_id, purge_persisted_cookies=...)
  │
  └── 2. execute(flow, session_id, resume=AgentResumePayload(resume_token, data))
          └── 消费 checkpoint ──► 合并 resume.data 至 state_vars ──► 跳过 navigate 直接 _finalize_node()
                  ──► 从 node_index + 1 接力执行后续节点

```

### 3.1 关键边界

* **URL 缺变量显式失败**：`_render_url` 采用严格占位符替换，缺失变量抛出 `missing_url_var:<key>`，交由 `on_failure`（`retry` / `return_direct`）处理。
* **`continue_on_success=False` 语义**：无论来自规则直通节点还是外部 Agent 续跑后的提示词节点，均在执行完本节点 `_finalize_node()`（含 `cookies.save`）后立即返回 `returned_direct`，跳过下游节点并触发终态内存清理。
* **锁释放顺序**：先在 `try/finally` 释放 `session_lock`，再执行 `clear_session_memory()`，避免持锁期间摘除/释放锁引发并发异常。

---

## 4. 完整配置契约示例（节点级 URL + 合并规则 + 节点级 Cookie）

```json
{
  "flow_name": "chained_order_flow",
  "version": "2.3.0",
  "description": "多节点独立 URL 与跨步结果接力；遇提示词挂起返回 awaiting_agent，外部 Agent 回传后落盘 Cookie 并续跑",
  "session_persistence": {
    "storage_dir": "./.demo_session_cookies",
    "default_domain_allowlist": ["example.internal"],
    "cookie_ttl_seconds": 3600,
    "atomic_write": true
  },
  "nodes": [
    {
      "node_id": "n_login",
      "node_name": "登录页",
      "url": "https://example.internal/login",
      "extract_rules": null,
      "extract_prompt": "完成登录并确认进入工作台",
      "continue_on_success": true,
      "on_failure": {
        "strategy": "retry",
        "retry_count": 1
      },
      "cookies": {
        "load": false,
        "save": true,
        "domains": ["example.internal"],
        "names": ["sid", "csrf_token"],
        "require_present": ["sid"],
        "on_missing": "return_direct"
      }
    },
    {
      "node_id": "n_detail",
      "node_name": "订单详情页",
      "url": "https://example.internal/orders/{order_id}/detail?tier={customer_tier}",
      "extract_rules": {
        "payment_status": {
          "selectors": [".pay-status", "[data-field='pay']"],
          "attr": "text",
          "transform": "trim",
          "required": true
        },
        "remark": "[data-testid='order-remark']"
      },
      "extract_prompt": "   ",
      "continue_on_success": true,
      "on_failure": {
        "strategy": "return_direct",
        "retry_count": 0
      },
      "cookies": {
        "load": true,
        "save": false,
        "domains": ["example.internal"],
        "require_present": ["sid"],
        "on_missing": "return_direct"
      }
    },
    {
      "node_id": "n_confirm",
      "node_name": "确认页（接收上一步/Agent 结果）",
      "url": "https://example.internal/orders/{order_id}/confirm?action={next_action}",
      "extract_rules": {
        "receipt_no": "#receipt"
      },
      "extract_prompt": null,
      "continue_on_success": false,
      "on_failure": {
        "strategy": "return_direct",
        "retry_count": 0
      },
      "cookies": {
        "load": true,
        "save": false,
        "domains": ["example.internal"],
        "require_present": ["sid"]
      }
    }
  ]
}

```

---

## 5. 安全与运维建议

* **凭据脱敏**：`save_merge` 返回与审计仅记录 `cookie_count`、`domains`、`digest_prefix`，不落盘明文 Cookie 值。
* **浏览器生命周期**：单次流程终态仅清内存 session 状态与槽位映射，不主动关闭常驻页；进程退出或池回收时再调用 `PlaywrightBrowserSession.close()`。
* **分布式扩展**：多实例部署时将 `_checkpoints` 迁入带 TTL 的外部存储（如 Redis），并校验 `resume_token` 归属的 `session_id`。
