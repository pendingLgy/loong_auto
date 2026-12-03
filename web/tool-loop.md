# Web 工具调用 Loop 设计

本文描述 Web 客户端中的工具调用执行 Loop，包括 SSE 工具消息落库、用户审批、本地工具执行、结果持久化、父子消息合并与云端续跑。

## 1. 目标与边界

Web 端工具 Loop 负责：

- 接收云端 SSE 工具调用消息；
- 将工具调用保存到本地 SSE 消息存储；
- 展示工具参数与审批按钮；
- 用户审批后调用本地网关执行工具；
- 将执行结果写入父消息的 `tool_call_messages`；
- 等待同一条 assistant 消息中的全部工具执行完成；
- 查询本地网关保存的最终执行结果；
- 将 `assistant + tool` 消息重新提交云端，继续对话 Loop。

职责边界：

```text
Web
  ├── 展示与审批
  ├── 组织工具结果
  └── 重新提交云端

Local Gateway
  ├── 工具准入与权限检查
  ├── 实际执行工具
  ├── 保存 pending_tool_tasks
  └── 保存 result_content / result_status

Cloud
  ├── LLM 调用
  ├── 生成 tool_calls
  └── 接收 tool 结果后继续推理
```

Web 不直接执行本地命令，也不直接访问云端接口；所有请求经过本地网关。

## 2. 核心文件

```text
web/app/src/
├── view/session/
│   ├── ChatPanel.tsx
│   └── ComposePromptEdit.tsx
├── runtime/session/
│   ├── executor.ts
│   ├── tool-execution-loop.ts
│   ├── message-merge.ts
│   └── types.ts
└── ...

web/ui/src/chat/
├── ChatAssistantMessage.tsx
└── ChatPromptInput.tsx
```

## 3. 数据结构

### 3.1 LocalChatMessage

工具相关字段：

```ts
interface LocalChatMessage {
  id: string | null;
  message_id?: string | null;
  parent_message_id?: string | null;
  role: string;
  status: string;
  content: string;
  tool_calls: Array<Record<string, unknown>> | null;
  remote_tool_calls?: Array<Record<string, unknown>> | null;
  tool_call_messages?: Array<Record<string, unknown>> | null;
  tool_call_id: string | null;
}
```

### 3.2 tool_calls

```json
[
  {
    "id": "call_00_...",
    "name": "list_directory",
    "arguments": {
      "path": "."
    },
    "location": "remote"
  }
]
```

本地合并后增加渲染标记：

```json
{
  "id": "call_00_...",
  "name": "list_directory",
  "arguments": {},
  "location": "remote",
  "executed": true
}
```

`executed` 只用于前端判断是否显示审批按钮，提交云端前会移除。

### 3.3 tool_call_messages

保存工具执行结果：

```json
[
  {
    "id": "call_00_...",
    "role": "tool",
    "status": "tool_called",
    "content": "{\"exit_code\":0,...}",
    "tool_call_id": "call_00_..."
  }
]
```

### 3.4 remote_tool_calls

仅包含需要在客户端执行的远程工具调用。

```json
[
  {
    "id": "call_00_...",
    "name": "list_directory",
    "arguments": {},
    "location": "remote"
  }
]
```

## 4. 总体流程

```text
Cloud SSE
  │
  │ event: tool_calling
  ▼
Executor
  ├── 保存 assistant tool_calling 消息
  ├── 保存 tool_calls
  ├── 保存 remote_tool_calls
  └── 保存 tool_call_messages
  │
  ▼
ChatPanel
  ├── 渲染工具参数
  └── 显示 [拒绝] [同意]
  │
  ▼
用户审批
  │
  ├── 拒绝 ──→ 保存 rejected 结果
  │
  └── 同意
        │
        ▼
Local Gateway
  ├── ToolExecutor 执行
  ├── 保存 result_content
  └── 保存 result_status
        │
        ▼
Web Tool Loop
  ├── 标记 tool executed
  ├── 更新父消息 tool_call_messages
  ├── 检查是否全部工具完成
  └── 全部完成
        │
        ▼
查询本地工具结果
  │
  ▼
提交 assistant + tool 消息到 Cloud
  │
  ▼
Cloud 继续下一轮
```

## 5. SSE 工具消息保存

### 5.1 工具调用消息

云端 `tool_calling` 事件包含：

```json
{
  "messages": [assistantMessage],
  "tool_call_messages": [],
  "tool_calls": [],
  "remote_tool_calls": []
}
```

Executor 调用 `saveToolCallMessages`，一个事件只保存一行 assistant 消息：

```ts
{
  id: message.id,
  message_id: message.id,
  parent_message_id: message.parent_message_id ?? null,
  role: "assistant",
  status: "tool_calling",
  content: message.content,
  tool_calls: event.tool_calls ?? message.tool_calls,
  tool_call_messages: event.tool_call_messages ?? null,
  remote_tool_calls: event.remote_tool_calls ?? null,
  history: false,
  streaming: false
}
```

### 5.2 工具结果消息

工具结果消息满足：

```text
role === "tool"
tool_call_id 存在
parent_message_id 存在
```

Executor 调用 `saveToolResultMessage`：

```ts
parent.tool_call_messages = [
  ...(parent.tool_call_messages ?? []),
  {
    id: message.id,
    role: "tool",
    status: message.status,
    content: message.content,
    tool_call_id: message.tool_call_id
  }
]
```

结果按 `id` 或 `tool_call_id` 去重。

### 5.3 父子 assistant 消息

`mergeMessagesByParent` 处理：

- 子消息为 assistant 且没有 `tool_calls`：内容追加到父消息；
- 子消息为 assistant 且有 `tool_calls`：合并 `tool_calls`、`remote_tool_calls`、`tool_call_messages`；
- 合并后删除子消息。

## 6. 审批与执行

### 6.1 用户审批

`ChatAssistantMessage` 的工具项显示：

```text
list_directory
  { "path": "." }
  [拒绝] [同意]
```

点击后调用 `ChatPanel.approveTool`。

### 6.2 调用本地网关

```text
POST /api/tools/{sessionId}/approved/{toolId}
```

请求：

```json
{
  "approved": true
}
```

`approved=false` 表示拒绝。

### 6.3 本地执行结果

`tool_handler_api.py` 执行后保存到待办任务表：

```text
pending_tool_tasks.result_content
pending_tool_tasks.result_status
```

结果状态：

```text
approved
rejected
failed
```

### 6.4 Web 更新本地工具消息

工具接口返回后，Tool Loop 调用：

```ts
sessionChatExecutor.saveToolResult(
  sessionId,
  parentMessageId,
  result,
);
```

Executor 会：

- 更新父消息 `tool_call_messages`；
- 给对应工具调用写入 `executed: true`；
- 保存本地消息存储；
- 通知 ChatPanel 刷新。

## 7. 提交条件

同一 assistant 消息可能包含多个工具调用：

```json
[
  {"id": "call_00_..."},
  {"id": "call_01_..."}
]
```

要求：

```ts
const allCalls = message.tool_calls ?? remoteCalls;

const allResolved = allCalls.every((call) =>
  toolMessages.has(String(call.id ?? call.tool_call_id ?? "")));

if (!allResolved || submitted.has(messageKey)) return;
```

只有全部工具都有结果时才提交：

```text
call_00 → tool result
call_01 → tool result
  ↓
全部完成
  ↓
提交云端
```

任意一个工具未完成：

```text
不提交
继续等待用户审批 / 执行
```

## 8. 查询最终结果并提交

### 8.1 查询本地结果

```text
GET /api/tools/{sessionId}/results?parent_message_id={assistantMessageId}
```

Web 请求：

```ts
const stored = await options.client().tools.results({
  sessionId,
  parent_message_id: message.id ?? undefined,
});
```

### 8.2 合并结果

查询结果覆盖本次审批返回值：

```ts
for (const toolMessage of stored) {
  if (toolMessage.tool_call_id) {
    toolMessages.set(toolMessage.tool_call_id, toolMessage);
  }
}
```

失败时回退使用 `tools.approve` 返回结果。

### 8.3 提交云端

```text
POST /api/cloud/session/{sessionId}/message
```

请求核心字段：

```json
{
  "parent_message_id": "assistant-message-id",
  "messages": [
    {
      "id": "assistant-message-id",
      "role": "assistant",
      "status": "tool_calling",
      "tool_calls": []
    },
    {
      "role": "tool",
      "tool_call_id": "call_00_...",
      "content": "..."
    }
  ]
}
```

提交前移除 `tool_calls` 中的 `executed` 字段，避免云端额外字段校验失败。

## 9. 去重与顺序

### 9.1 工具调用去重

按工具调用 `id` 合并：

```text
tool_calls
remote_tool_calls
tool_call_messages
```

同一 `id` 只保留一份。

### 9.2 工具结果顺序

按父消息 `tool_calls` 顺序生成 tool 消息：

```ts
const allCalls = message.tool_calls ?? calls;

const orderedToolMessages = allCalls
  .map((call) => toolMessages.get(String(call.id)))
  .filter(Boolean);
```

### 9.3 消息顺序

历史消息与本地 SSE 消息统一按 `created` 排序后展示。

## 10. 状态机

```text
tool_calling
  │
  ├── 用户拒绝 → rejected
  │
  ├── 执行失败 → failed
  │
  └── 执行成功 → approved
        │
        ▼
全部工具完成
        │
        ▼
提交云端
        │
        ▼
继续 SSE running / stop
```

## 11. 关键约束

1. 工具执行必须经过本地网关；
2. Web 不直接执行命令；
3. 一个 SSE 工具事件只保存一行 assistant 消息；
4. `tool_calls` 与 `remote_tool_calls` 按 `id` 去重；
5. 工具结果按 `tool_call_id` 归属父消息；
6. 只有全部工具完成才允许提交云端；
7. 提交云端前必须移除 `executed` 等前端字段；
8. 父子 assistant 消息合并后只保留父消息；
9. 工具结果显示在父消息 `tool_call_messages` 中；
10. 查询结果失败时允许回退到审批接口返回值。

## 12. 排查清单

### 出现两条 assistant 消息

检查：

- `running` 消息与 `tool_calling` 消息的 `id` 是否不同；
- 是否收到非空 `running` content；
- 是否存在 `parent_message_id`；
- 是否执行了 `mergeMessagesByParent`。

### 审批按钮仍然显示

检查父消息：

```json
"tool_calls": [
  {
    "id": "call_00_...",
    "executed": true
  }
]
```

或 `tool_call_messages` 是否包含对应 `tool_call_id`。

### 工具全部完成但未提交

检查：

- `toolMessages` 是否包含所有 `tool_calls[].id`；
- `submitted` 是否已经记录该消息；
- `parent_message_id` 是否正确；
- `events.submit` 是否返回错误。

### 云端继续执行但工具结果为空

检查：

- `pending_tool_tasks.result_content` 是否写入；
- 查询接口是否使用正确的 `parent_message_id`；
- Web 是否在全部审批完成后才查询。

## 13. 验证命令

在仓库根目录执行：

```powershell
bun run --filter '@loong/ui' typecheck
bun run --filter '@loong/web' typecheck
bun run build:web
```

本地网关 Python 变更：

```powershell
uv run --project local python -m compileall -q local/src/loong_local
```
