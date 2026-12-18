# ChatExecutor 返回方法与消息执行流程

对应实现：

```text
web/app/src/runtime/session/executor.ts
```

`createChatExecutor()` 返回一个 `ChatExecutor` 对象。它负责维护 Web 端聊天消息队列、SSE 连接、消息合并、持久化，以及向页面组件发布更新。

## 1. 返回对象的方法

| 方法 | 返回值 | 作用 |
| --- | --- | --- |
| `initLastPageMessages(session_id, messages)` | `void` | 把历史消息写入该会话的内存消息列表并持久化。 |
| `enqueue(message)` | `void` | 把一条消息加入待发送队列；普通消息会追加本地 USER 消息，工具续跑消息不会再追加 USER 消息。 |
| `new_chat(message)` | `Promise<string 或 undefined>` | 为新会话构造并加入待发送队列；成功返回 `undefined`，本地入队异常时返回错误文本。 |
| `start()` | `void` | 启动或复用 SSE 连接，并尝试发送待处理队列。 |
| `stop()` | `void` | 关闭 SSE 连接并清理重连、超时等定时器。 |
| `pendingCount()` | `number` | 返回本地存储中待发送队列的数量。 |
| `messages(sessionId)` | `LocalChatMessage[]` | 返回指定会话的本地消息列表；首次访问时从 localStorage 加载。 |
| `saveToolResult(sessionId, parentMessageId, result)` | `void` | 把工具执行结果写入会话消息，并把结果合并到父工具调用消息。 |
| `clearAll()` | `void` | 停止连接并清空内存队列、内存消息、监听器、重试计数和持久化队列。 |
| `remove_session(sessionId)` | `void` | 删除指定会话的消息、队列、监听器和 busy 状态。 |
| `subscribe(sessionId, listener)` | `() => void` | 注册该会话的消息更新监听器，返回取消订阅函数。 |

## 2. 内部状态

```text
storage
  localStorage 队列和消息持久化

queues
  message_id -> PendingChatMessage
  待发送消息队列

busySessions
  正在提交中的 session_id 集合

messages
  session_id -> LocalChatMessage[]
  会话本地消息缓存

listeners
  session_id -> 界面刷新回调

attempts
  message_id -> 提交失败重试次数

connection
  当前 SSE 连接、是否已连接、握手/空闲定时器

reconnectTimer
  SSE 断开后的重连定时器
```

## 3. 发送消息到处理消息的执行流程

### 3.1 已有会话发送消息

```text
ComposePromptEdit.handleSend
        |
        v
sessionChatExecutor.enqueue(message)
        |
        +--> 生成 pending.message_id
        +--> appendUserMessage()
        |       +--> pending.messages 为空时追加 USER 消息
        |       +--> localStorage 保存消息
        +--> publish_listener()
        |       +--> ChatPanel.syncMessages()
        +--> queues.set(message_id, pending)
        +--> persistQueue()
        +--> start()
                |
                v
              connect()
                |
                +--> 创建 SSE 连接
                +--> onOpen()
                +--> drain()
                        |
                        v
                 submitPending(pending)
                        |
                        v
             POST events.submit
             /api/cloud/session/{sessionId}/message
                        |
                        +--> 成功
                        |      +--> 工具续跑时标记父消息 tool_all_submit_flag
                        |      +--> queues.delete()
                        |      +--> attempts.delete()
                        |      +--> busySessions.delete()
                        |      +--> persistQueue()
                        |
                        +--> 失败
                               +--> attempts + 1
                               +--> 小于 3 次：保留队列，稍后重试
                               +--> 达到 3 次：
                                      删除队列项
                                      创建 ERROR 本地消息
                                      appendErrorEvent()
                                      publish_listener()
```

### 3.2 新会话发送第一条消息

```text
ComposePromptEdit.handleSend
        |
        v
sessionChatExecutor.new_chat(message)
        |
        +--> 构造 PendingChatMessage
        +--> appendUserMessage()
        +--> queues.set(message_id, pending)
        +--> persistQueue()
        |
        +--> 成功返回 undefined
        +--> 本地入队异常返回错误文本
        |
        v
navigate /chat/{sessionId}

ChatPanel.loadingHistoryList()
        |
        +--> 历史消息 total < 1
        |
        v
sessionChatExecutor.start()
        |
        v
connect() -> SSE onOpen -> drain() -> submitPending()
```

当前 `new_chat()` 不直接调用 `events.submit`；它只负责把第一条消息写入本地消息和队列。新会话页面在确认历史消息为空后调用 `start()`，才真正建立 SSE 连接并提交队列。

### 3.3 工具执行后的续跑

```text
工具执行 Loop
        |
        +--> tools.approve(...)
        +--> saveToolResult(...)
        |       +--> appendToolCalledEvent()
        |       +--> mergeParentToolsData()
        |              +--> 合并 tool_calls / remote_tool_calls
        |              +--> 合并 tool_call_messages
        |              +--> markExecutedToolCalls()
        |              +--> markToolSubmitFlag()
        |
        +--> 所有工具完成
                |
                v
          chatExecutor.enqueue({
            session_id,
            parent_message_id,
            messages: [工具结果消息]
          })
                |
                v
          appendUserMessage() 跳过
                |
                v
          queues.set()
                |
                v
          SSE 已连接 / 重新连接
                |
                v
          submitPending()
                |
                v
          POST events.submit
                |
                v
          提交成功后标记父消息 tool_all_submit_flag
```

工具续跑时 `messages` 已经携带完整工具结果，因此不会额外追加一条用户消息。

## 4. SSE 事件到消息合并

SSE 连接位于：

```text
web/app/src/runtime/session/sse.ts
```

连接流程：

```text
fetch GET /api/cloud/sse/subscribe?clientId=...
        |
        +--> 401 时调用 TokenManager.refresh()
        +--> 解析 SSE 的 event/data/id/retry
        +--> onOpen()
        +--> onEvent()
        +--> 断线时 onError()/onClose()
```

执行器在 `handleEvent()` 中处理事件：

```text
SSE event
    |
    v
JSON.parse(event.data) -> LoopEvent
    |
    v
读取 payload.last_message_event
    |
    +--> ALL_MESSAGES
    |        直接返回
    |
    +--> STOP
    |        appendParentStopMessage()
    |        scheduleIdleClose()
    |        publish_listener(session_id)
    |        提前返回
    |
    +--> ERROR
    |        appendErrorMessage()
    |        scheduleIdleClose()
    |        publish_listener(session_id)
    |        提前返回
    |
    +--> CONNECTED
    |        清除握手定时器
    |        标记连接已建立
    |
    +--> START
    |        清除空闲定时器
    |        appendStartEvent()
    |
    +--> THINKING_START / THINKING_ITEM_*
    |    / THINKING_END
    |        appendThinkingEvent()
    |
    +--> MESSAGE_START / MESSAGE_DELTA / MESSAGE_END
    |        appendMessageEvent()
    |
    +--> TOOL_CALLING
    |        appendToolCallingEvent()
    |        mergeParentToolsData()
    |
    +--> TOOL_CALLED
    |        appendToolCalledEvent()
    |        mergeParentToolsData()
    |
    v
publish_listener(sessionId)
    |
    v
ChatPanel.syncMessages()
    |
    v
界面刷新消息列表
```

### 4.1 各事件对消息的修改

| 事件 | 处理 |
| --- | --- |
| `START` | 创建流式 ASSISTANT 消息，`streaming=true`。 |
| `MESSAGE_START` | 重置消息内容，写入 START 状态。 |
| `MESSAGE_DELTA` | 累加消息内容。 |
| `MESSAGE_END` | 用完整内容覆盖消息，`history=true`、`streaming=false`。 |
| `THINKING_START` | 创建 thinking 子消息。 |
| `THINKING_ITEM_*` | 累加 thinking 内容。 |
| `THINKING_END` | 写入最终 thinking 内容并标记历史消息。 |
| `TOOL_CALLING` | 创建/更新工具调用父消息，并合并远端工具调用。 |
| `TOOL_CALLED` | 创建/更新 TOOL 子消息，并合并到父消息的 `tool_call_messages`。 |
| `STOP` | 把停止内容追加到父消息或当前消息，设置 `stop_flag`，并安排空闲关闭 SSE。 |
| `ERROR` | 新增 ASSISTANT ERROR 消息；存在父消息时把错误内容追加到父消息并设置 `stop_flag`，同时安排空闲关闭 SSE。 |
| `ALL_MESSAGES` | 当前分支直接忽略。 |

`TOOL_CALLING` 和 `TOOL_CALLED` 合并完成后还会调用 `markExecutedToolCalls()` 和 `markToolSubmitFlag()`，维护工具执行与提交标记。

## 5. 连接与队列控制

### 5.1 SSE 连接生命周期

```text
start()
  -> connect()
       -> handshakeTimer 5 秒
       -> onOpen
            -> connected = true
            -> drain()
       -> onClose
            -> 清空当前 connection
            -> 如果仍有 work，1 秒后 reconnect
```

已有连接时再次 `connect()` 会清除空闲定时器并执行 `drain()`，不会重建 SSE。

### 5.2 空闲关闭

收到 `STOP` 或 `ERROR` 后调用：

```ts
scheduleIdleClose(current)
```

如果没有待发送队列和忙会话，40 秒后关闭 SSE。

### 5.3 队列发送

```text
drain()
  |
  +--> loading_queue() 从 localStorage 恢复队列
  +--> 取 queues 的第一个消息
  +--> 如果该 session 正在提交，直接返回
  +--> busySessions.add(session_id)
  +--> submitPending(next)
```

`busySessions` 用于防止同一会话同时提交多个请求。当前 `drain()` 只检查队首消息所属会话是否 busy；如果队首会话正忙，队列会等待后续事件或重新连接再次 `drain()`。

另外，`submitPending()` 成功后只删除当前队列项和 busy 标记，不会主动调用 `drain()` 发送下一条；下一条通常要等后续 SSE 事件、重新连接或再次调用 `start()` 时才会被处理。

## 6. 当前实现边界与注意事项

1. `new_chat()` 当前只负责把第一条消息加入消息列表和队列，不直接调用 `start()` 或 `events.submit()`；新会话页面在历史消息为空时会调用 `start()`。
2. `new_chat()` 成功返回 `undefined`，本地入队异常返回错误文本；返回值不表示云端提交是否成功。
3. `new_chat()` 构造 pending 时会携带 `thinking_level`、`parent_message_id` 和 `messages`，但不会自动发布 listener 通知。
4. `new_chat()` 不经过单独的同步提交，因此云端提交失败时由队列重试逻辑处理。
5. `submitPending()` 成功后不会主动继续发送队列中的下一条，需要等待后续 SSE 事件、重新连接或重新调用 `start()`。
6. `saveToolResult()` 本身不调用 `publish_listener()`，聊天面板是否刷新取决于后续 `enqueue()`、事件处理或页面刷新。
7. `subscribe()` 同一会话只保留一个 listener，后注册的会替换前一个。
8. `clearAll()` 不会清空 localStorage 中的会话消息，只清空持久化队列。
9. `remove_session()` 会清理该会话的内存消息、localStorage 消息、队列项、listener、busy 状态和对应 `attempts`。
10. `initLastPageMessages()` 会原地按 `created` 倒序排序传入消息，并且不按消息 ID 去重。
11. `pendingCount()` 读取 localStorage 队列，不直接读取内存 `queues`。
12. `drain()` 只检查队首消息所属会话是否 busy，队首会话忙时不会跳过它去处理后面的队列项。
13. `compensationTimer` 当前仅有声明和清理逻辑，没有实际启动位置。

## 7. 相关文件

```text
web/app/src/runtime/session/executor.ts
web/app/src/runtime/session/sse.ts
web/app/src/runtime/session/storage.ts
web/app/src/runtime/session/types.ts
web/app/src/runtime/session/sse-message-util.ts
web/app/src/runtime/session/tool-execution-loop.ts
web/app/src/view/session/ChatPanel.tsx
web/app/src/view/session/ComposePromptEdit.tsx
```
