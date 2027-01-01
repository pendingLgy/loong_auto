# 项目协作规范

## 适用范围

本文件适用于整个仓库。修改模块前，先阅读相关设计文档及该目录下更具体的 AGENTS.md。用户当前明确要求优先于本文中的项目约定。

## 项目与文档

本项目为 Vibe Coding 平台，采用云端推理、本地执行的 Monorepo 架构。仓库已进入分模块实现阶段，部分文档仍可能保留规划内容；以当前代码和用户最新要求为准。

开始相关工作前按需阅读：

- [整体架构](docs/architecture-design.md)：系统组成、职责与架构边界。
- [技术栈](docs/technology-stack.md)：按大模块组织的技术选型。
- [工程模块结构](docs/project-structure.md)：工程模块、子模块及依赖关系。
- [Web 聊天执行器](web/chat-executor.md)：消息提交与 SSE 事件时序。
- [Web 消息同步](web/message-sync.md)：历史消息加载与增量同步流程。
- [Web 工具调用 Loop](web/tool-loop.md)：Web 工具状态展示与审批交互。
- [Local AgentLoop 架构](local/AGENT_LOOP.md)：本地 AgentLoop、SubLoopWorker、Cloud SSE Bridge 与工具执行流程。
- [Cloud SSE Channel Manager 流程](cloud/SSE_CHANNEL_MANAGER_FLOW.md)：Cloud 内存 SSE 通道、帧队列与会话任务管理。
- [LLM SSE 事件状态流转](cloud/LLM_SSE_EVENT_FLOW.md)：Cloud SSE 事件协议与状态流转。

文档存在冲突时，以用户最新明确要求和整体架构为依据修正相关内容，不沿用过期选型。技术栈文档中的历史 CLI 表述不构成新增 CLI 用户入口的依据。

## 架构约束

- 用户端仅支持 TUI、Web、Electron，不新增独立 CLI 用户入口。
- 所有用户端业务请求必须经过 Python 本地网关访问云端，云端事件也经网关分发。
- 本地网关统一管理 Cloud SSE 连接、事件分发、工具准入、权限审批、工具执行、工具结果回传、日志和本地状态。
- 通信采用 HTTP / HTTPS + SSE，不引入 WebSocket。
- 云端负责 LLM 调用、消息与上下文管理、工具调用链检查、SSE 通道管理和对话任务编排。
- 本地 AgentLoop / SubLoopWorker 负责按 `sub_id` 消费事件、持久化 `pending_tool_tasks`、调用 ToolRunner 执行本地工具，并在同一 `parent_message_id` 下全部工具进入终态后自动提交工具结果续跑 Cloud。
- Web 负责消息展示、工具状态展示与人工审批交互；不负责工具执行、工具结果回传或云端续跑，也不直接执行本地命令。
- 工具模块不依赖界面，不承担 LLM 推理；云端不直接操作用户本地工作区。
- 界面与本地网关的生命周期分离，关闭单个界面不应直接终止其他入口的任务。
- 日志与可靠业务状态分别管理，不以日志代替审批或执行状态持久化。
- 工具状态事件（`tool_waiting_approved`、`tool_running`、`tool_called`）由 Local AgentLoop 产生；工具结果以 `approval_status` / `run_status` 持久化并通过 SSE 同步。

## 技术基线

- 本地服务及云端服务使用 Python，uv 管理工程和依赖。
- TUI 使用 TypeScript、SolidJS、`@opentui/solid`，Bun 管理工程和运行。
- Web 使用 TypeScript、SolidJS 2、Solid Router、Kobalte、Tailwind CSS 4、Effect、Vite，Bun 管理前端工程。
- Electron 共享 Web 界面，宿主负责系统集成及启动或复用 Python 本地服务。
- Effect 用于 TypeScript 客户端层；Python 异步逻辑使用 asyncio。
- TUI 与 Web 可以共享契约和客户端能力，不跨终端与 DOM 渲染器复用界面组件。
- 具体框架版本、模块内部依赖与兼容性在对应模块设计或工程初始化时确定，避免提前引入无明确需求的依赖。

## 工程组织

- 遵循工程模块结构文档中的职责与依赖边界。
- 按实现需要逐步创建目录，不批量生成无用途的空目录。
- 模块目录不等于独立部署服务，避免提前拆分微服务。
- Python 包声明明确依赖，不依赖手动修改导入路径。
- 不提交虚拟环境、依赖目录、构建产物、运行日志或本地凭证。

## 文档编写

- 项目文档默认使用中文，技术标识保留原名。
- 架构图和流程图使用 `text` 代码块，不使用 Mermaid。
- 架构文档仅保留整体架构、模块职责、边界和主要交互，不增加技术方向章节或实现细节。
- 技术栈文档按大模块编写，不展开子模块内部设计。
- 工程结构文档目录层级只展开到子模块，不展开文件、类或内部目录。
- 接口、协议字段、数据模型、状态机和实现细节在后续模块设计文档中补充。
- 变更已确定的架构时，检查相关文档的一致性；不将推荐或待验证技术写成已实现事实。

## 开发与验证

- 修改前检查现有文件，保留用户已有变更；控制改动范围，不进行无关重构。
- 网络边界校验输入；文件和命令操作遵循工作区与本地权限策略。
- 工具调用考虑去重、超时、取消和故障恢复；断线重连不得盲目重复执行有副作用的操作。
- 工具执行 Loop 必须等待同一 `parent_message_id` 下全部工具完成/拒绝后，由 Local AgentLoop 自动续跑 Cloud，不能按单个工具提前提交，也不要由 Web 重复提交工具结果。
- 工具审批完成后统一通过 Local AgentLoop 的 `on_process_tool` / ToolRunner 流程恢复；用户停止生成使用 Cloud SSE stop 控制，不要通过关闭全局 SSE 连接代替停止请求。
- Cloud 在模型请求前通过 `complete_tool_messages()` 维护工具调用链；Local 通过 `max_turn_count` 限制单次消息的工具轮次。
- 日志覆盖请求转发与执行链路，但不记录令牌、认证头或系统凭证；内容日志需要脱敏与明确策略。
- 代码变更运行对应模块已配置的必要检查；尚未建立测试或构建命令时如实说明，不声称通过未执行的验证。
- 纯文档修改检查引用、术语、目录层级与架构一致性，不为文档改动新增测试框架。
- 模块实现文档放在对应模块目录，例如 Web 执行器文档放在 `web/`，Local AgentLoop 架构文档放在 `local/`，Cloud SSE 协议与通道流程文档放在 `cloud/`。
- 交付时简要说明修改内容、验证结果及尚未解决的限制。
