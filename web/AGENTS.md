# web 协作规范

本文作用于 `web/`，补充根目录 [AGENTS.md](../AGENTS.md)。

## 职责边界

- `web/app` 是 SolidJS 浏览器应用，负责页面、布局、交互与应用状态。
- `web/ui` 是 `@loong/ui` 组件库，负责可复用组件、主题 token 与组件预览。
- `web/api` 是 `@loong/web-api`，负责接口契约、请求类型、客户端入口与响应类型。
- 应用只通过本地网关访问后端；禁止直连云端接口或在页面中直接书写 `fetch`。
- Web 负责工具审批交互、工具执行 Loop 组织与云端续跑；不直接执行本地命令。
- 工具实际执行、权限校验与结果落盘属于 `local`；LLM 推理与编排属于 `cloud`。

## 目录约定

```text
web/
├── AGENTS.md
├── UI_Spec.md
├── chat-executor.md
├── message-sync.md
├── tool-loop.md
├── package_list.md
├── app/
│   ├── package.json
│   ├── index.html
│   ├── vite.config.ts
│   ├── tsconfig.json
│   └── src/
│       ├── App.tsx
│       ├── main.tsx
│       ├── styles.css
│       ├── assets/icons/
│       ├── context/
│       ├── event-bus/
│       ├── page/
│       ├── runtime/
│       │   ├── http/
│       │   ├── i18n/
│       │   └── session/
│       ├── store/
│       └── view/
│           ├── layout/
│           ├── login/
│           ├── project/
│           ├── server/
│           ├── session/
│           ├── setting/
│           └── user/
├── api/
│   ├── package.json
│   ├── tsconfig.json
│   └── src/
│       ├── core.ts
│       ├── index.ts
│       ├── endpoints/
│       └── types/
└── ui/
    ├── package.json
    ├── tsconfig.json
    ├── preview/
    └── src/
        ├── assets/
        ├── chat/
        ├── i18n/
        ├── menu/
        ├── messages/
        ├── workspace/
        ├── index.ts
        └── styles.css
```

## 分层规则

### app

- `view/`：页面与布局；`layout/` 只处理区域结构。
- `view/session/`：会话页面、消息列表、输入框、SSE 增量渲染与工具块。
- `context/`：Provider、hooks 与业务组合。
- `event-bus/`：应用内事件定义与发布订阅，不替代 SSE 或本地消息存储。
- `store/`：状态与持久化；store 不包含组件逻辑。
- `runtime/http/`：请求客户端，不直接写页面请求。
- `runtime/i18n/`：语言词典；中文使用 `t(key, fallback)` 的 fallback。
- `runtime/session/`：会话执行器，包括消息队列、SSE、存储、消息合并与工具执行 Loop。
- `assets/icons/`：应用图标组件。

### runtime/session

- `executor.ts`：消息队列、提交、SSE 生命周期、事件分发与工具结果保存。
- `sse.ts`：SSE 连接与事件解析。
- `storage.ts`：消息、队列等本地持久化。
- `sse-message-util.ts`：父子消息合并、工具字段归一化与 `executed` 标记。
- `tool-execution-loop.ts`：自动/人工工具执行、结果查询与云端续跑。
- `types.ts`：会话、消息、事件和执行器类型。

规则：

- 执行器不负责 UI 渲染和工具实际执行。
- 工具执行必须经过本地网关，不在 Web 内启动进程或写文件。
- 全部工具完成前不得提交云端续跑。
- 提交前移除仅用于渲染的 `executed` 等字段。

### api

- `endpoints/` 按业务模块划分接口文件。
- 每个接口使用 `defineEndpoint`，地址、请求类型与响应类型写在一起。
- `core.ts` 保存请求核心类型、客户端抽象与通用处理。
- `types/` 保存请求、响应、原始 payload 与错误类型。
- `@loong/web-api` 编译到 `dist`，应用通过 `@loong/web-api` 导入。
- 修改 API 类型后先构建 `@loong/web-api`，再检查 `@loong/web`。

### ui

- 组件按类别放在 `ui/src` 子目录，通过 `ui/src/index.ts` 导出。
- 组件按 [UI_Spec.md](UI_Spec.md) 使用 Indigo 主色、Light/Dark、4px 间距与圆角规范。
- `preview/` 是独立 Vite 预览应用，不参与应用构建。
- 样式只使用 Tailwind 工具类，主题 token 放 `ui/src/styles.css`。
- 工具执行块、审批按钮和执行结果由 `chat/ChatAssistantMessage.tsx` 统一渲染。

## 状态与 Context

- `GlobalContext`：主题模式。
- `LayoutContext`：左右栏宽度、展开状态、拖动事件。
- `LocaleContext`：语言状态、词典与翻译。
- `ServerContext`：同源网关健康检查、访问令牌、配置弹窗与测试连接。
- `LoginContext`：登录状态与用户信息。
- `SessionContext`：会话列表、当前会话、创建与切换。
- `SideNavContext`：侧边栏会话分组、固定与展开状态。
- `event-bus`：跨组件事件；持久化数据仍由 store 与执行器管理。

## 依赖与导入

- 工作区依赖统一使用根 `package.json` 的 `catalog`，包内写 `"catalog:"`。
- 应用依赖 `@loong/ui`、`@loong/web-api`、SolidJS 2、Solid Router、Kobalte、Effect 等。
- `@loong/ui` 以源码形式被 Vite 消费，不预打包。
- `@loong/web-api` 使用 `dist` 类型与产物，不直接引用其 `src/` 内部文件。
- 不新增未使用的依赖；替换依赖时同步更新 catalog 与 `package_list.md`。

## UI 规范

- 遵循 [UI_Spec.md](UI_Spec.md)。
- 禁止 `<style>`、`style={...}` 内联样式与组件级 CSS 文件。
- 主题通过根节点 `.dark` 与 Tailwind `dark:` 变体实现。
- 表单错误显示在输入框下方，使用 `aria-invalid` 与 `role="alert"`。
- 文案统一经 `LocaleContext` 的 `t()` 获取。

## 工具调用 Loop

- 工具调用消息先由执行器保存，再由 ChatPanel 组织执行。
- `read` 和 `full` 模式自动执行；`edit` 模式下 `arguments.dangerous === true` 需要人工审批。
- 全托管模式不自动展开危险工具，但执行逻辑与其他模式一致。
- 同一工具不得重复执行；自动执行与人工审批共享去重状态。
- 工具执行结果写入 `tool_call_messages`，并标记对应 `tool_calls[].executed`。
- 父子消息合并完成后再标记执行状态。
- 全部工具完成并查询到结果后，才能提交云端。

## 文档

- [chat-executor.md](chat-executor.md)：消息提交与 SSE 事件时序。
- [message-sync.md](message-sync.md)：历史消息加载与增量同步流程。
- [tool-loop.md](tool-loop.md)：工具调用、审批、执行与续跑时序。
- 文档默认中文；时序、流程图使用 `text` 代码块，不使用 Mermaid。
- 修改执行器、SSE 或工具 Loop 后同步更新对应文档。

## 验证

在仓库根目录执行：

```powershell
bun install
bun run typecheck
bun run build:api
bun run build:web
bun run --filter '@loong/ui' build:preview
```

- 修改 API 后必须先构建 `@loong/web-api`。
- 修改应用或 UI 后至少保证 `typecheck` 与 `build:web` 通过。
- 不在 `web` 中引入测试框架；集成测试放 `local/tests` 或后续 e2e 目录。
