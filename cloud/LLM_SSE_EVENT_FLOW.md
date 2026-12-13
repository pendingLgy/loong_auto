# LLM SSE 事件状态流转

本文描述云端对话 SSE 中 `LoopEvent.last_message_event` 的状态流转，基于当前 `events_api.py`、`agent/loop.py` 和模型适配器实现。

涉及文件：

- `src/loong_cloud/api/events_api.py`
- `src/loong_cloud/agent/loop.py`
- `src/loong_cloud/agent/adapters/openai.py`
- `src/loong_cloud/agent/adapters/deepseek.py`
- `src/loong_cloud/agent/adapters/claude.py`
- `shared/contracts/src/loong_contracts/common/llm_message_constant.py`

## 1. 连接与提交

```text
Client
  │
  ├─ GET /api/events/chat/{client_id}/sse
  │    ├─ 创建 EventSession(queue, task, busy)
  │    ├─ 首帧发送 LoopEvent(connected)
  │    └─ 空闲每 15s 发送 heartbeat
  │
  └─ POST /api/events/chat/{client_id}/messages/{session_id}
       ├─ 检查 SSE 连接
       ├─ 检查 session 忙碌状态
       ├─ 保存用户消息
       ├─ 记录 save_contexts
       └─ 创建 _run_dialogue 任务
```

提交请求体包含：

```text
enable_summary: bool | None = True
parent_message_id: str | None
thinking_level: str | None
```

`enable_summary` 决定 AgentLoop 是否追加最终 `all_messages` 汇总事件。

## 2. GlobalMessageStatus

| 状态 | 值 | 说明 |
|---|---|---|
| `CONNECTED` | `connected` | SSE 建连成功 |
| `HEARTBEAT` | `heartbeat` | 空闲心跳 |
| `START` | `start` | 模型流开始，内容为空 |
| `MESSAGE_START` | `message.start` | 文本消息块开始，内容为空 |
| `MESSAGE_DELTA` | `message.delta` | 文本消息增量 |
| `MESSAGE_END` | `message.end` | 文本消息块结束，可携带完整文本 |
| `THINKING_START` | `thinking.start` | thinking 整体开始，内容为空 |
| `THINKING_ITEM_START` | `thinking.item.start` | thinking 子项开始 |
| `THINKING_ITEM_DELTA` | `thinking.item.delta` | thinking 子项增量 |
| `THINKING_ITEM_END` | `thinking.item.end` | thinking 子项结束，content 为换行符 `\n` |
| `THINKING_END` | `thinking.end` | thinking 整体结束，返回完整 thinking 内容 |
| `TOOL_CALLING` | `tool_calling` | 返回完整工具调用数据 |
| `TOOL_CALLED` | `tool_called` | 工具结果消息状态，不作为顶层 LoopEvent 发送 |
| `STOP` | `stop` | 模型流结束，返回 usage |
| `ALL_MESSAGES` | `all_messages` | 完整消息汇总，不包含 usage |
| `ERROR` | `error` | 错误事件或错误消息状态 |

## 3. 普通文本回复

```text
connected
   │
   ▼
start
   │
   ▼
message.start
   │
   ▼
message.delta ──▶ message.delta ──▶ ...
   │
   ▼
message.end
   │
   ▼
stop (usage)
   │
   ▼
all_messages (summary=true)     (仅 enable_summary=true)
```

说明：

- `start` 由适配器在模型流开始时发送，内容为空；
- `message.start` 表示文本块开始；
- `message.delta` 携带文本增量；
- `message.end` 表示文本块结束；
- `stop` 携带完整文本和 token usage，AgentLoop 将其作为 response；
- `all_messages` 由 AgentLoop 在 `enable_summary=true` 时追加。

不同适配器可能省略部分内容为空的边界事件，但 `message.delta` / `stop` 是客户端更新文本的关键事件。

## 4. thinking 回复

```text
connected
   │
   ▼
start
   │
   ▼
thinking.start
   │
   ▼
thinking.item.start
   │
   ▼
thinking.item.delta ──▶ thinking.item.delta ──▶ ...
   │
   ▼
thinking.item.end
   │
   ▼
thinking.end
   │
   ▼
message.start
   │
   ▼
message.delta ──▶ message.delta ──▶ ...
   │
   ▼
message.end
   │
   ▼
stop / tool_calling
   │
   ▼
all_messages (summary=true)
```

说明：

- `thinking.item.delta` 与 `thinking.item.end` 用于多段 thinking；
- `THINKING_ITEM_END` 的 content 为换行符 `\n`，用于分隔 thinking 子项；
- `THINKING_END` 表示 thinking 整体结束，返回完整 thinking 内容；
- thinking 事件和最终文本事件通过 `id` / `parent_message_id` 关联；
- `TOOL_CALLING` 也可能出现在 thinking 之后。

## 5. 工具调用

```text
connected
   │
   ▼
start
   │
   ▼
message.start
   │
   ▼
message.delta ──▶ ...
   │
   ▼
message.end
   │
   ▼
tool_calling
   │
   ├─ 本地工具：立即执行并附带 tool_call_messages
   └─ 远程工具：remote_tool_calls 返回客户端
   │
   ▼
all_messages (summary=true)     (仅 enable_summary=true)
```

`tool_calling` 帧：

```text
messages             = assistant 工具调用消息
tool_call_messages   = 本地工具结果（TOOL_CALLED）
tool_calls           = 全部工具调用
remote_tool_calls    = 客户端待执行工具
last_message_event   = "tool_calling"
```

- 本地工具在当前轮执行，结果通过 `tool_call_messages` 返回；
- 远程工具在 `remote_tool_calls` 中返回，由客户端执行后再次提交；
- 工具结果消息的 `status` 使用 `tool_called`，但不会作为顶层 LoopEvent 发送。

## 6. enable_summary 行为

```text
enable_summary = true   (默认)
  -> 模型流事件
  -> AgentLoop 追加 summary=true 的 all_messages
  -> all_messages 包含完整 messages

enable_summary = false
  -> 模型流事件
  -> 直接结束
  -> 不追加 all_messages 汇总
```

注意：

- `all_messages` 由 AgentLoop 生成，不是适配器事件；
- 客户端不应把 `all_messages` 当作必达事件；
- `all_messages` 不包含 usage 数据。

## 7. 异常流程

```text
running / thinking / tool_calling 过程中异常
   │
   ├─ event: error
   │    data: {error:false, messages:[错误 assistant 消息]}
   │
   ├─ event: stop
   │    data: {error:true, messages:[错误 assistant 消息]}
   │
   └─ 关闭本轮加载状态
```

异常路径会先发送 `error`，再发送 `error=true` 的 `stop`。

## 8. 心跳与断开

```text
GET /api/events/chat/{client_id}/sse
   │
   ├─ event: connected
   │
   ├─ 15 秒无消息
   │    └─ event: heartbeat
   │
   └─ 客户端断开
        ├─ 取消 stream task
        ├─ 取消对话任务
        ├─ 清空队列
        └─ 移除 EventSession
```

## 9. 状态机总图

```text
                    ┌──────────────┐
                    │  connected   │
                    └──────┬───────┘
                           │
                           ▼
                    ┌──────────────┐
                    │    start     │
                    └──────┬───────┘
                           │
             ┌─────────────┴─────────────┐
             │                           │
             ▼                           ▼
   ┌──────────────────┐        ┌──────────────────┐
   │ thinking.start   │        │  message.start   │
   └────────┬─────────┘        └────────┬─────────┘
            │                           │
            ▼                           ▼
   ┌──────────────────┐        ┌──────────────────┐
   │ thinking.item.*  │        │  message.delta   │
   └────────┬─────────┘        └────────┬─────────┘
            │                           │
            ▼                           ▼
   ┌──────────────────┐        ┌──────────────────┐
   │  thinking.end    │        │   message.end    │
   └────────┬─────────┘        └────────┬─────────┘
            │                           │
            └─────────────┬─────────────┘
                          ▼
                 ┌──────────────────┐
                 │ stop /           │
                 │ tool_calling     │
                 └────────┬─────────┘
                          │
                          ▼
                 ┌──────────────────┐
                 │  all_messages    │
                 │  summary=true    │
                 └──────────────────┘
```

空闲时：

```text
任意等待状态 -> heartbeat
```

异常时：

```text
任意处理状态 -> error -> stop(error=true)
```

## 10. 事件字段

```text
LoopEvent
  ├─ client_id
  ├─ session_id
  ├─ error
  ├─ summary
  ├─ last_message_event
  ├─ messages
  ├─ tool_call_messages
  ├─ tool_calls
  └─ remote_tool_calls
```

## 11. 最终消息保存

`HeartbeatStreamingResponse` 在发送以下事件时触发保存：

```text
stop
tool_calling
thinking.end
```

随后通过后台队列执行：

```text
save_stop_message(event)
  -> session_store.get_by_session_id(...)
  -> message_store.add_message(...)
```

- 保存任务不随 SSE 断连取消；
- 连接关闭前等待已提交保存任务完成；
- `save_contexts` 使用后移除，重复事件不会重复保存。

## 12. 前端处理建议

```text
connected                -> 保持连接
heartbeat                -> 忽略
start                    -> 初始化助手消息
message.start            -> 开始文本块
message.delta            -> 追加助手文本
message.end              -> 结束文本块
thinking.start           -> 开始 thinking 展示
thinking.item.start      -> 开始 thinking 子项
thinking.item.delta      -> 追加 thinking 内容
thinking.item.end        -> 结束 thinking 子项
thinking.end             -> 结束 thinking 整体
tool_calling             -> 展示工具调用；处理 remote_tool_calls
stop                     -> 当前模型回复结束
all_messages             -> 完整汇总；客户端不应假设必达
error=true               -> 显示错误并停止加载
```

## 13. 当前限制

- `all_messages` 不是稳定必达事件；
- `enable_summary=false` 时不会产生 `all_messages` 汇总；
- thinking 的边界事件可能因适配器不同而缺失；
- `THINKING_ITEM_END` 只返回换行符，客户端应保留已累积的 thinking 内容；
- 当前工具调用不会在同一轮自动继续调用模型；
- 仅支持单 worker，不支持跨进程 SSE 分发。
