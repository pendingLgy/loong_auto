# Web 聊天执行器时序

本文对应 `web/app/src/runtime/session/executor.ts`，描述 Web 聊天执行器的消息提交、SSE 事件处理和停止生成时序。

相关文件：

- `executor.ts`：消息队列、提交、SSE 生命周期与事件分发。
- `sse.ts`：SSE 连接与事件解析。
- `storage.ts`：消息与发送队列的 localStorage 持久化。
- `ChatPanel.tsx`：消费执行器消息并刷新消息列表。
- `ComposePromptEdit.tsx`：发送消息与停止生成按钮。
- `runtime/session/tool.ts`：提交工具审批决定。

## 消息提交

```text
用户 / Compose
    │
    │ enqueue(message)
    ▼
ChatExecutor
    ├── 保存用户消息到本地消息存储
    ├── 创建 PendingChatMessage
    ├── queues.set(messageId, pending)
    ├── persistQueue()
    └── 启动/复用全局 SSE 连接
    │
    ▼
SSE onOpen
    │
    ▼
drain()
    ├── loading_queue()
    ├── 取队列第一条消息
    ├── 检查 busySessions
    ├── busySessions.add(sessionId)
    └── submitPending()
    │
    ▼
submitPending()
    ├── 组装 AddMessageRequest
    ├── POST /api/cloud/session/{sessionId}/message
    │
    ├── 成功
    │     ├── queues.delete(messageId)
    │     ├── attempts.delete(messageId)
    │     ├── busySessions.delete(sessionId)
    │     └── persistQueue()
    │
    └── 失败
          ├── attempts + 1
          ├── 记录错误
          ├── busySessions.delete(sessionId)
          ├── 未超过 3 次：保留队列并重试
          └── 超过 3 次：移出队列
```

## SSE 连接

```text
ChatExecutor.connect()
  ├── GET /api/cloud/sse/subscribe
  ├── 5 秒握手超时
  ├── onOpen -> connected=true，触发 drain()
  ├── 连接断开 -> 1 秒后重连，最多 5 次
  └── 每 5 秒检查事件活跃时间
        └── 超过 20 秒无事件 -> 关闭当前连接并重连
```

连接为全局单 SSE 连接，心跳不再触发“无任务关闭”；心跳只用于维持本地连接活跃度。

## SSE 事件处理

```text
接收 SSE event
    │
    ▼
handleEvent(current, event)
    ├── CONNECTED
    │     └── 标记连接可用，清理握手定时器
    │
    ├── ALL_MESSAGES / DONE
    │     └── 忽略（完成状态由 STOP/ERROR 驱动）
    │
    ├── START / MESSAGE_START / MESSAGE_DELTA / MESSAGE_END
    │     └── appendMessageEvent()
    │
    ├── THINKING_*
    │     └── appendThinkingEvent()
    │
    ├── TOOL_CALLING
    │     └── appendToolCallingEvent()
    │           ├── 保存 assistant 工具调用
    │           ├── 合并 tool_calls / remote_tool_calls
    │           └── 合并已有 tool_call_messages
    │
    ├── TOOL_WAITING_APPROVED / TOOL_RUNNING / TOOL_CALLED
    │     └── appendToolCalledEvent()
    │           ├── 按消息 id 或 tool_call_id 合并工具结果子消息
    │           ├── 更新 run_status / approval_status
    │           └── 保存到父消息 tool_call_messages
    │
    ├── STOP
    │     └── appendStopMessage()
    │           └── 标记对应消息和父消息 stop_flag = true
    │
    └── ERROR
          ├── 有 session_id 和 messages -> appendErrorMessage()
          └── 无 session 上下文 -> onServerError()
    │
    ▼
publish_listener(sessionId)
    │
    ▼
ChatPanel
    ├── 读取 executor.messages(sessionId)
    ├── 重新合并消息
    └── 更新消息列表
```

## 停止生成

当前会话正在生成时，`ChatPromptInput` 显示停止按钮：

```text
用户点击停止
  │
  ▼
ComposePromptEdit.stopSee()
  └── serverApiClient.events.stop({sessionId})
        └── POST /api/cloud/sse/{sessionId}/stop
              └── Local AgentLoop.stop_sub_event(sub_id, session_id)
                    └── Cloud /api/events/chat/{sessionId}/stop
                          └── session_stop[sessionId] = True
```

Cloud 停止当前模型流后会向 SSE 发送 `stop`（或异常时发送 `error`），Web 仍通过 `handleEvent` 的 `STOP` / `ERROR` 分支结束等待状态。停止按钮不直接关闭 Web 的全局 SSE 连接。
