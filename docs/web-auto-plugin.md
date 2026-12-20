# Web 自动化插件 · 节点字段定义与插件设计文档

---

## 第一部分：节点字段定义文档

本规范覆盖插件编排所需的两类核心定义：**流程编排节点（DAG `Node`）**与**页面元素/动作绑定（`Target` / `dom_scope` / `policy`）**，并严格区分**草稿/画布态**与**发布/执行态**。

### 1. 流程编排节点（`flow.json` -> `nodes[]`）

| 字段 | 类型 | 必填 | 默认值 | 说明与约束 |
| --- | --- | --- | --- | --- |
| `id` | `string` | 是 | - | 插件内唯一节点标识，建议 `^[a-z][a-z0-9_]{1,63}$` |
| `name` | `string` | 是 | - | 展示名称，供画布与审计日志使用 |
| `kind` | `enum` | 是 | - | `action`（原子动作）、`branch`（条件分流）、`group`（仅画布分组/折叠，编译期剥离） |
| `action_id` | `string` | 条件 | - | `kind=action` 时必填，引用动作库中的原子动作（如 `open_page`、`capture_nodes`、`fill_node`、`select_option`、`click_node`、`wait_visible`） |
| `params` | `object` | 否 | `{}` | 动作入参映射，支持字面量或四级作用域引用（`defaults.*`、`inputs.*`、`secrets.*`、`vars.*`） |
| `target` | `object` | 条件 | - | 交互类动作的目标节点定位契约（见 1.1） |
| `dom_scope` | `object` | 否 | 系统默认 | DOM 过滤规则与语义提示词（见 1.2），变更纳入 `flow_hash` |
| `save_as` | `object` | 否 | `{}` | 步骤输出写回 `vars` 的映射，如 `{"order_id": "data.id"}` |
| `policy` | `object` | 否 | 继承插件级 | 步级超时、重试与错误处理覆盖（见 1.3） |
| `enabled` | `boolean` | 否 | `true` | 是否参与编译；`false` 时静态校验检查可达性或跳过执行 |

#### 1.1 `target`（页面节点定位/绑定字段）

| 字段 | 类型 | 必填 | 说明与约束 |
| --- | --- | --- | --- |
| `ref` | `string` | 否 | 当前快照短编号（如 `e12`），仅用于实时抓取/调试回填，**发布态不单独依赖 `ref`** |
| `selector_priority` | `string[]` | 否 | 定位回退顺序，如 `["testid", "role", "label", "css"]` |
| `testid` | `string` | 否 | `data-testid` 属性值 |
| `role` | `object` | 否 | `{"role": "textbox", "name": "收货人", "exact": true}` |
| `label` | `string` | 否 | 关联表单 Label 文本 |
| `css` | `string` | 否 | 兜底 CSS 选择器（禁止依赖易变绝对路径） |
| `frame_path` | `string[]` | 否 | iframe 嵌套路径（按层级标识） |
| `field_type` | `enum` | 否 | `text` / `number` / `select` / `checkbox` / `radio` / `date` / `button` |

#### 1.2 `dom_scope`（DOM 范围过滤与提示词字段）

| 字段 | 类型 | 必填 | 默认值 | 校验规则 |
| --- | --- | --- | --- | --- |
| `prompt` | `string` | 否 | `""` | 1～2 句关注指令（≤ 300 字符）；禁止包含明文凭证、金额阈值或跨站点逻辑 |
| `root_selectors` | `string[]` | 否 | `[]` | 限定检索容器；为空时默认当前视口或顶层激活弹窗 |
| `include_roles_or_tags` | `string[]` | 否 | 常见交互控件 | 白名单过滤，优先保留可交互角色或标签 |
| `exclude_selectors` | `string[]` | 否 | `["nav","aside","[aria-hidden='true']"]` | 黑名单剪枝，在提取节点前直接剔除 |
| `attribute_allowlist` | `string[]` | 否 | `["name","aria-label","placeholder","data-testid"]` | 仅提取稳定语义属性，降低噪音与 Token |
| `max_nodes` | `integer` | 否 | `30` | 范围 `1 ~ 100`，超出上限按视口优先级截断 |

#### 1.3 `policy`（步级执行策略字段）

| 字段 | 类型 | 必填 | 默认值 | 说明与约束 |
| --- | --- | --- | --- | --- |
| `timeout_ms` | `integer` | 否 | `15000` | 单步超时毫秒数 |
| `max_retries` | `integer` | 否 | `1` | 瞬态错误（`transient`）最大重试次数 |
| `backoff_ms` | `integer` | 否 | `500` | 重试退避间隔 |
| `interaction_fallback` | `enum` | 否 | `native_then_dom` | 受控组件兜底策略：`native_only` / `native_then_dom` |
| `on_error` | `enum` | 否 | `abort` | `abort`（终止并进 `cleanup`）、`skip`（跳过）、`review`（标记 `needs_review`） |

### 2. 连线、清理与画布专属字段

* **`edges[]`**：`{"id": "e1", "from": "n_fill", "to": "n_submit", "when": "vars.form_valid == true", "kind": "next|pass|fail"}`
* **`cleanup[]`**：与 `nodes[]` 同构的收尾步骤列表，在 `finally` 阶段按序执行。
* **画布专属字段（仅存 `draft/canvas.json`，发布编译时剥离）**：`viewport`、`positions`、`edge_waypoints`、`collapsed_groups`。

---

## 第二部分：插件设计文档（文件持久化 + 可视化编辑）

### 1. 设计目标与边界

* **单一职责**：插件承载声明式流程契约、可视化草稿、不可变版本快照与运行留证；不承载浏览器进程池管理、底层 Playwright 动作实现或上层 Agent 主循环。
* **文件即权威**：所有配置、草稿、版本与留证均以目录/文件持久化，支持离线审阅、Git 管控与原子回滚。
* **编辑态与执行态分离**：画布坐标与未完备草稿隔离在 `draft/`，仅通过静态校验的快照进入 `versions/` 并由 `current.json` 指向。

### 2. 目录与文件规范

```text
plugins/<plugin_id>/
├── manifest.json                  # 对外契约：id、version、inputs/outputs Schema、风险与策略
├── current.json                   # 原子指针：{"version": "1.2.0", "flow_hash": "sha256:..."}
├── draft/
│   ├── meta.json                  # draft_rev、base_version、updated_at、last_validation
│   ├── flow.draft.json            # 草稿 DAG（允许断边、未填参、未绑定 target、dom_scope 草稿）
│   └── canvas.json                # 坐标、折点、缩放、分组折叠
├── versions/
│   └── v<version>/
│       ├── manifest.json          # 发布时固化的只读契约
│       ├── flow.json              # 发布时固化的只读 DAG（已剥离 canvas 字段）
│       └── checksum.sha256        # flow_hash 与文件摘要
└── runs/
    └── <run_id>/
        ├── receipt.json           # 脱敏回执（status、outputs、failed_step_id、artifact_refs）
        ├── steps.jsonl            # 逐行步骤明细（含 dom_scope 摘要哈希，不含明文 secrets）
        ├── screenshot.png         # 关键/失败截图（可选）
        └── trace.zip              # 浏览器追踪（可选）

```

### 3. 核心模块与职责

1. **Draft Store（草稿读写器）**：负责 `draft/` 三文件的防抖保存与读取；以 `draft_rev` 做乐观锁校验，冲突拒绝覆盖。
2. **Validator & Hasher（静态校验器）**：检查入口可达、无非法环路、动作引用存在、变量作用域合规、`dom_scope` 边界与禁词规则；将 `manifest`、`flow` 与 `dom_scope` 纳入规范化计算生成 `flow_hash`。
3. **Publisher（版本发布器）**：校验通过后在 `versions/v<version>/` 生成只读快照与 `checksum.sha256`，再原子替换 `current.json`。
4. **Plan Compiler（执行计划编译器）**：读取指定版本（或草稿试运行快照）的 `flow.json`，剥离画布元数据，编译为只读执行计划与 `cleanup` 队列。
5. **Slot & Runtime Guard（槽位与收尾守卫）**：按 `session_id` / 槽位获取排他锁与隔离浏览器上下文；维护 `defaults < inputs < secrets < vars` 四级作用域；先执行 `dom_scope` 确定性剪枝再按需映射；在 `finally` 强制执行 `cleanup`、写 `runs/<run_id>/` 留证并释放锁。

### 4. 一致性、并发与安全红线

* **原子写入与互斥**：JSON 更新先写同目录临时文件（`.<name>.tmp.<pid>`），`flush` + `os.fsync` 后 `os.replace`；保存草稿、发布与切换 `current.json` 均持目录级 `.lock` 文件锁。
* **试运行与回滚**：画布试运行写入独立 `runs/draft_<run_id>/`，不改 `current.json`；回滚只需原子切回历史 `versions/v<version>/`。
* **强脱敏边界**：凭证仅以引用键在 `secrets` 层由宿主注入，禁止写入 `flow.json`、`draft/`、`steps.jsonl` 与 `receipt.json`。
