# Web 聊天执行器时序

本文对应 `web/app/src/runtime/session/executor.ts`，描述 Web 聊天执行器的消息提交与 SSE 事件处理时序。

相关文件：

- `executor.ts`：消息队列、提交、SSE 生命周期与事件分发。
- `sse.ts`：SSE 连接与事件解析。
- `storage.ts`：消息与发送队列的 localStorage 持久化。
- `ChatPanel.tsx`：消费执行器消息并刷新消息列表。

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
    └── connect()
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

## SSE 事件

```text
Cloud
    │
    │ SSE 连接建立
    ▼
ChatExecutor.connect()
    ├── GET /api/cloud/sse/subscribe
    ├── 启动 5 秒握手超时
    └── onOpen
          ├── connected = true
          └── drain()
    │
    ▼
接收 SSE event
    │
    ▼
handleEvent()
    ├── drain()
    │
    ├── all_messages
    │     └── 忽略
    │
    ├── heartbeat
    │     └── 无任务时 10 秒后关闭 SSE
    │
    ├── connected
    │     └── 标记连接可用
    │
    ├── start / running
    │     └── appendAssistant()
    │           ├── 空内容跳过
    │           ├── 同 id：追加 content
    │           └── 新 id：创建 assistant 消息
    │
    ├── tool_calling
    │     └── saveToolCallMessages()
    │           ├── status = tool_calling
    │           ├── 保存 tool_calls
    │           ├── 保存 remote_tool_calls
    │           └── 保存 tool_call_messages
    │
    ├── tool_called
    │     └── saveToolResultMessage()
    │
    └── stop
          └── 标记最后一条消息结束
    │
    ▼
publish_listener(sessionId)
    │
    ▼
ChatPanel
    ├── 读取 executor.messages(sessionId)
    ├── 增量合并工具字段
    ├── assembleMessagesByParent()
    └── 更新消息列表
```
