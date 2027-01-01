# Cloud SSE Channel Manager 流程

本文描述 `cloud/src/loong_cloud/agent/sse_channel_manager.py` 中 `SSEChannelManager` 和 `ClientSSEChannel` 的内存通道模型、SSE 帧流转、会话任务执行与清理流程。

相关文件：

- `cloud/src/loong_cloud/agent/sse_channel_manager.py`
- `cloud/src/loong_cloud/api/events_api.py`
- `cloud/src/loong_cloud/agent/sse_response.py`
- `cloud/src/loong_cloud/agent/loop.py`
- `cloud/src/loong_cloud/app.py`

## 1. 职责与模型

`SSEChannelManager` 在单个 Cloud worker 进程内管理所有 `client_id` 的内存通道：

- 一个 `client_id` 对应一个 `ClientSSEChannel`；
- 每个通道维护一个 `client_id` 级 SSE 帧队列；
- 通道内维护 `sub_id -> session_id` 和 `session_id -> sub_id` 映射；
- 每个 `session_id` 维护独立的后台对话任务、忙碌状态、停止标记和保存上下文；
- 后台模型流通过 `run_sse_stream()` 写入对应 client 的帧队列；
- SSE 响应从帧队列读取帧并发送给客户端。

标识关系：

```text
client_id    一个 Local 网关实例；对应 Cloud 的一条 SSE 长连接
sub_id       发起对话的本地/Web 连接标识
session_id   对话会话标识；在通道内对应一个对话任务
```

## 2. 数据结构

### 2.1 ClientSSEChannel

```text
client_id
connected                   当前通道是否在线
queue_maxsize               帧队列最大长度（默认 1024）
frame_queue                 deque[str]，待发送的 SSE frame
dropped_frames              因队列满而被丢弃的旧帧数量

sub_sessions                dict[sub_id, set[session_id]]
session_to_sub              dict[session_id, sub_id]
session_tasks               dict[session_id, asyncio.Task]
session_busy                dict[session_id, bool]
session_stop                dict[session_id, bool]
session_contexts            dict[session_id, MessageSaveContext]
```

核心方法：

| 方法 | 作用 |
| --- | --- |
| `register_session(sub_id, session_id)` | 登记 `sub_id` / `session_id` 双向关系，并初始化 busy/stop 状态 |
| `set_busy(session_id, busy)` / `is_busy(session_id)` | 设置/查询会话是否正在执行 |
| `request_stop(session_id)` / `should_stop(session_id)` | 设置/查询会话停止标记 |
| `put_frame(frame)` | 写入 SSE 帧；队列满时移除最旧帧并增加 `dropped_frames` |
| `get_frame()` | 非阻塞弹出队首帧 |
| `drain_frames(limit=None)` | 非阻塞批量弹出帧 |
| `clean_session(session_id)` | 清理单个 session 的任务、状态和上下文 |
| `clean()` | 标记断连、清空队列、取消所有 session task 并清空映射 |

### 2.2 SSEChannelManager

```text
_channels      dict[client_id, ClientSSEChannel]
_lock          asyncio.Lock，保护 channels 的创建、移除和清理
_heartbeat_task  全局心跳后台任务
_queue_maxsize   创建新通道时使用的帧队列容量
```

## 3. 总体流程

```text
                         ┌──────────────────────────────┐
                         │        Cloud API             │
                         │  events_api / SSEChannelManager│
                         └───────────────┬──────────────┘
                                         │
              GET /chat/sse_sub          │ POST /chat/{sub_id}/messages/{session_id}
                     │                   │ POST .../retry
                     ▼                   ▼
          get_or_create_channel     run_sse_stream(...)
                     │                   │
                     │                   ├─ register_session(sub_id, session_id)
                     │                   ├─ 取消该 session 旧任务
                     │                   ├─ session_busy = True
                     │                   └─ create_task(_runner)
                     │                            │
                     │                            ▼
                     │                  ModelExecutor + AgentLoop
                     │                            │
                     │                            │ loop.run_sse() frames
                     │                            ▼
                     │                  channel.put_frame(frame)
                     │                            │
                     │                            ▼
                     │                  ┌──────────────────┐
                     └─────────────────>│ frame_queue      │
                                        │ deque[str]       │
                                        └────────┬─────────┘
                                                 │ get_frame()
                                                 ▼
                                      SSE events() generator
                                                 │
                                                 ▼
                                      HeartbeatStreamingResponse
                                                 │
                                                 ▼
                                             Browser/Local
```

每个 client 的帧队列是所有 session 共享的；帧本身携带 `sub_id`、`session_id` 等 `LoopEvent` 字段，由下游根据字段区分。

## 4. SSE 连接建立流程

入口：`GET /api/events/chat/sse_sub`，请求头 `X-Client-ID`。

```text
1. 读取 client_id
2. SSEChannelManager.get_or_create_channel(client_id)
     ├─ 获取 _lock
     ├─ channel 不存在或 channel.connected 为 false
     │    └─ 创建新的 ClientSSEChannel
     ├─ await heartbeat_loop()
     │    └─ 如无全局心跳任务，创建 broadcast_heartbeat task
     └─ 返回 channel
3. 返回 HeartbeatStreamingResponse
     ├─ events() 首帧 yield connected
     ├─ 循环 channel.get_frame()
     │    ├─ 无帧 -> await asyncio.sleep(0.5)
     │    └─ 有帧 -> yield frame
     └─ on_close -> SSEChannelManager.clear_client(client_id)
```

说明：

- `events()` 直接轮询 `channel.get_frame()`，当前 `events_api` 没有使用 `drain_frames()` 或 `iter_frames()`；
- `connected` 帧在 SSE 响应建立时立即发出，客户端收到后即可提交消息；
- 每次 `get_or_create_channel()` 都会尝试确保心跳任务存在；
- 同一个 `client_id` 已存在且 `connected=true` 时复用现有 channel。

## 5. 消息提交、重试与任务创建流程

入口：

```text
POST /api/events/chat/{sub_id}/messages/{session_id}
POST /api/events/chat/{sub_id}/messages/{session_id}/retry
```

共同流程：

```text
1. 读取 X-Client-ID 对应的 client_id
2. 从 SSEChannelManager 获取 channel
     ├─ 不存在或未连接 -> 返回 connection fail
     └─ is_session_busy(client_id, session_id) -> 返回会话正在执行
3. 保存/加载消息并检查工具调用链
4. 构造 ModelConfig、ModelRequest、MessageSaveContext
5. SSEChannelManager.run_sse_stream(...)
     ├─ get_or_create_channel(client_id)
     ├─ channel.register_session(sub_id, session_id)
     ├─ 写入 save_context
     ├─ 若同 session 旧 task 未完成 -> cancel()
     ├─ channel.set_busy(session_id, True)
     ├─ 创建 _runner 后台任务
     └─ channel.session_tasks[session_id] = task
```

提交和重试的差异：

- 提交：调用 `message_store.add_message(body)` 返回消息，执行工具链检查、注入系统提示词；
- 重试：先调用 `message_store.add_message(body)`，若返回为空则调用 `load_history_message(...)` 加载历史消息，再注入系统提示词；
- 两者最终都通过 `run_sse_stream()` 启动新的会话任务。

`run_sse_stream()` 返回后台 `asyncio.Task`，API 不等待模型流结束，而是立即返回提交结果。

### 5.1 _runner 后台任务

```text
async with ModelExecutor(supplier) as executor:
    loop = AgentLoop(
        executor=executor,
        config=config,
        local_executor=effective_local_tool_executor,
        request=request,
    )
    async with aclosing(loop.run_sse()) as stream:
        async for frame in stream:
            if not channel.connected:
                break
            if channel.should_stop(session_id):
                executor.stop_sse()
                break
            channel.put_frame(frame)

finally:
    channel.set_busy(session_id, False)
    if channel.session_tasks.get(session_id) is current_task:
        channel.session_tasks.pop(session_id, None)
```

执行要点：

- 模型流帧只写入当前 `client_id` 的 channel；
- `channel.connected=false` 时停止消费；
- `channel.should_stop(session_id)=true` 时调用 `executor.stop_sse()` 并结束当前流消费；
- 任务结束或异常后，`finally` 清理 busy 标记和 task 引用；
- `busy` 为 false 后允许同 session 再次提交或重试。

## 6. 帧队列流程

### 6.1 写入帧

`ClientSSEChannel.put_frame(frame)`：

```text
如果 channel.connected=false -> 直接丢弃
如果 queue_maxsize > 0 且队列已满
  -> popleft 最旧帧
  -> dropped_frames += 1
  -> 记录丢弃日志
append(frame)
```

默认 `queue_maxsize=1024`。队列只保存 SSE 字符串帧；不会按 session 单独创建队列。

### 6.2 读取帧

`events_api.events()` 当前读取方式：

```text
frame = channel.get_frame()
if frame is None:
    await asyncio.sleep(0.5)
else:
    yield frame
```

`SSEChannelManager` 还提供：

```text
get_frame(client_id)              -> 单个 client 的队首帧
drain_frames(client_id, limit)    -> 批量取帧
iter_frames(client_id, ...)       -> 持续异步迭代，每批最多 batch_size 帧
```

当前 API 使用 `get_frame()` 轮询；`iter_frames()` 作为可复用的异步迭代接口保留。

## 7. 心跳流程

心跳由 `SSEChannelManager` 的全局后台任务负责：

```text
首次 get_or_create_channel()
  └─ heartbeat_loop()
       └─ asyncio.create_task(broadcast_heartbeat())

broadcast_heartbeat()
  └─ 每 HEARTBEAT_INTERVAL_SECONDS（默认 5 秒）
       └─ 遍历所有 channel
            ├─ 未连接的 channel：跳过
            └─ 已连接 channel
                 ├─ 构造 LoopEvent(
                 │      last_message_event=heartbeat,
                 │      client_id=client_id,
                 │      time=utcnow().isoformat()
                 │  )
                 └─ channel.put_frame(heartbeat_event.to_sse())
```

说明：

- 心跳按 `client_id` 广播，不带 `sub_id`、`session_id`；
- 心跳帧和业务帧写入同一个 `frame_queue`；
- `broadcast_heartbeat()` 使用 `while self._heartbeat_task` 判断任务存活；
- 当前实现没有单独的 `stop_heartbeat()` 方法，SSE 通道关闭时通过 `clear_client()` 移除通道，心跳任务本身继续等待后续通道。

## 8. 停止生成流程

入口：`POST /api/events/chat/{session_id}/stop`，请求头 `X-Client-ID`。

```text
events_api.stop_session()
  ├─ 从 SSEChannelManager 获取 client_id 对应 channel
  ├─ channel 不存在或未连接 -> 返回 connection fail
  ├─ channel.request_stop(session_id)
  │    └─ session_stop[session_id] = True
  └─ 返回 Response.ok(msg="停止中")
```

后续由该 session 的 `_runner` 在读取下一帧前检查：

```text
if channel.should_stop(session_id):
    executor.stop_sse()
    break
```

`request_stop()` 不立即取消 `_runner` task，也不直接清理 session；真正结束发生在 `_runner` 的下一轮循环判断或任务清理阶段。

## 9. 会话清理与连接关闭流程

### 9.1 清理单个 session

`ClientSSEChannel.clean_session(session_id)`：

```text
1. 从 session_to_sub 移除并取得 sub_id
2. 从 sub_sessions[sub_id] 移除 session；sub_id 集合为空时删除 sub_id
3. 移除 session_tasks / session_busy / session_stop / session_contexts
```

### 9.2 清理整个 client 通道

`SSEChannelManager.clear_client(client_id)`：

```text
1. 加 _lock，从 _channels 弹出 client_id 对应 channel
2. channel.clean()
     ├─ connected = False
     ├─ frame_queue.clear()
     ├─ 取消所有未完成的 session_tasks
     ├─ 清空 sub_sessions / session_to_sub
     ├─ 清空 session_tasks / session_busy / session_stop / session_contexts
3. 记录清理日志
```

触发方式：

- `HeartbeatStreamingResponse` 的 `on_close` 回调调用 `clear_client(client_id)`；
- SSE 响应异常、客户端断开后的后台排空超时等路径最终进入 `on_close`。

### 9.3 SSE 响应保存联动

`events_api.save_stop_message(event)` 由 `HeartbeatStreamingResponse.on_save_event` 在以下事件时触发：

```text
stop / tool_calling / thinking_end / error
```

保存流程：

```text
save_stop_message(event)
  ├─ 校验 event.session_id / event.messages
  ├─ TOOL_CALLING 时提取 ToolDetail
  ├─ 查询会话对应 workspace
  └─ message_store.add_message(saved)
```

`HeartbeatStreamingResponse` 在客户端已断开时仍会继续读取 stream 直到 DONE/ERROR，然后调用 `on_close`；保存回调不依赖客户端连接是否存活。

## 10. 主要方法调用关系

| 调用方 / 场景 | SSEChannelManager 方法 | 结果 |
| --- | --- | --- |
| SSE 建立连接 | `get_or_create_channel`、`heartbeat_loop` | 创建/复用通道并确保心跳任务 |
| SSE generator | `get_frame` | 轮询下一帧 |
| 提交/重试消息 | `get_channel`、`is_session_busy` | 校验连接和会话忙状态 |
| 提交/重试消息 | `run_sse_stream` | 创建后台对话任务并写入 channel |
| 停止生成 | `get_channel`、`channel.request_stop` | 标记 session_stop |
| SSE 关闭 | `clear_client` | 清理通道、任务和队列 |
| 状态查询 | `is_session_busy`、`list_sessions` | 查询会话状态与映射 |
| 批量取帧 | `drain_frames`、`iter_frames` | 非阻塞/异步迭代读取帧 |

## 11. 当前实现边界

- 所有通道、队列和 session 状态都保存在当前进程内存，不支持多 worker 跨进程分发；
- `frame_queue` 是 `client_id` 级共享队列，队列满时丢弃最旧帧；
- `_channels` 的创建和移除由 `_lock` 保护；
- 一个 `client_id` 对应一个 SSE 通道，可复用多个 `sub_id` 和多个 `session_id`；
- session 的任务、忙状态、停止状态和保存上下文均按 `session_id` 保存；
- `SSEChannelManager.start()` 当前只记录启动日志，不启动心跳；心跳任务在首次创建通道时启动；
- `events_api` 当前以 0.5 秒间隔轮询 `channel.get_frame()` 发送帧。
