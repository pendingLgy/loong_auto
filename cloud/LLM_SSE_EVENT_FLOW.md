# LLM SSE 事件状态流转

本文描述 Cloud 对话 SSE 的事件协议、状态流转，以及 Local 网关桥接和工具执行的当前实现。

涉及文件：

- `cloud/src/loong_cloud/api/events_api.py`
- `cloud/src/loong_cloud/agent/loop.py`
- `cloud/src/loong_cloud/agent/adapters/openai.py`
- `cloud/src/loong_cloud/agent/adapters/deepseek.py`
- `cloud/src/loong_cloud/agent/adapters/claude.py`
- `cloud/src/loong_cloud/agent/adapters/gemini.py`
- `cloud/src/loong_cloud/agent/message_check.py`
- `cloud/src/loong_cloud/storage/message_store.py`
- `cloud/src/loong_cloud/core/sse_connection_manager.py`
- `shared/contracts/src/loong_contracts/agent/models.py`
- `shared/contracts/src/loong_contracts/common/llm_message_constant.py`
- `local/src/loong_local/loop/agent_loop.py`
- `local/src/loong_local/loop/brige/cloud_sse_bridge.py`
- `local/src/loong_local/loop/tool/tool_runner.py`
- `local/src/loong_local/api/proxy_sse_api.py`
- `local/src/loong_local/api/proxy_message_api.py`

## 1. 标识与隔离

一次 SSE 通信涉及三个 ID：

```text
client_id
  Local 网关实例标识，通过 X-Client-ID 请求头传给 Cloud；
  一个 client_id 对应一条 Cloud SSE 长连接。

sub_id
  浏览器/用户连接标识，当前通常使用 x-user-token；
  出现在 Cloud 提交路径、ModelRequest.sub_id 和 LoopEvent.sub_id 中。

session_id
  聊天会话 ID，用于定位消息历史与工具任务。
```

隔离规则：

- Cloud `EventSession` 按 `tenant_id + user_id + client_id` 存储；
- 同一个 Cloud SSE 连接可以复用多个 `session_id` 和多个 `sub_id`；
- 对话事件携带 `LoopEvent.sub_id`，Local Bridge 按 `sub_id` 路由到对应下游订阅；
- `connected`、`heartbeat` 是连接级事件，通常不带 `sub_id`，会广播给该 `client_id` 下的所有订阅；
- `LoopEvent.client_id` 表示 Cloud 连接对应的 `client_id`，不再作为订阅隔离键。

## 2. 连接与提交

### 2.1 建立 SSE 连接

```text
Local Gateway
  │
  └─ GET /api/events/chat/sse_sub
       Header: X-Client-ID: <client_id>
       ├─ 创建 EventSession(queue, task, busy)
       ├─ 首帧发送 LoopEvent(last_message_event=connected, client_id=client_id)
       └─ 空闲时每 5 秒发送 LoopEvent(last_message_event=heartbeat, client_id=client_id)
```

Local 侧对应请求：

```text
GET /api/cloud/sse/subscribe
  └─ Local /sse/subscribe
       ├─ 启动 sub_id 对应的 AgentLoop worker（不主动建立 Cloud 连接）
       ├─ 订阅 Bridge 的 downstream 队列
       └─ 向浏览器发送 connected，随后转发 downstream 事件
```

### 2.2 提交消息

```text
POST /api/events/chat/{sub_id}/messages/{session_id}
  Header: X-Client-ID: <client_id>
  Body: AddMessageRequest
```

处理步骤：

```text
1. 从 X-Client-ID 读取 client_id
2. 按 tenant_id + user_id + client_id 查找 EventSession
3. 检查 SSE 连接存在且当前 session 不忙碌
4. 保存用户消息，并对历史消息执行工具调用链完整性检查
5. 注入系统提示词（角色、文件说明、异常处理）
6. 创建 ModelRequest(
       client_id=client_id,
       sub_id=sub_id,
       session_id=session_id,
       parent_message_id=...,
       messages=...,
       tools=...,
       enable_summary=...,
       thinking_level=...
   )
7. 创建 _run_dialogue 后台任务
8. 将 AgentLoop 事件按 session_id 写入 EventSession 队列
```

重试接口：

```text
POST /api/events/chat/{sub_id}/messages/{session_id}/retry
```

重试会重新加载会话历史，并使用同一套 SSE 事件输出。

Local 侧提交入口：

```text
POST /api/cloud/session/{session_id}/message
  -> AgentLoop.on_send_messages(loop_config, session_config, messages)
       -> 确保 sub_id 对应的 worker 运行
       -> 保存本轮模型与会话配置，供后续自动回传工具结果使用
       -> CloudSSEBridge.ensure_connected(sub_id, headers)
       -> POST /api/events/chat/{sub_id}/messages/{session_id}
```

Cloud SSE 连接由 Local 首次提交消息时按需建立，而不是由浏览器订阅动作直接建立。

### 2.3 停止生成

```text
Web
  │ POST /api/cloud/sse/{session_id}/stop
  ▼
local proxy_sse_api.stop
  └─ AgentLoop.stop_sub_event(sub_id, session_id)
       └─ cloud_client.events.stop(session_id, headers=worker.config.headers)
            └─ POST /api/events/chat/{session_id}/stop
                 ├─ Header: X-Client-ID
                 └─ channel.session_stop[session_id] = True
```

Cloud 对话循环检测到 `session_stop[session_id]` 后调用 `executor.stop_sse()`，停止当前模型流并发送 `STOP`：

```text
STOP
  content = 已收集的文本
  没有已收集文本时 content = ""
  tool_calls = None
```

停止生成只中断当前会话的这一轮流式回复，不会删除会话或消息历史。

## 3. GlobalMessageStatus

| 状态 | 值 | 产生方 | 说明 |
|---|---|---|---|
| `CONNECTED` | `connected` | Cloud / Local | SSE 建连成功 |
| `HEARTBEAT` | `heartbeat` | Cloud / Local | 空闲保活心跳 |
| `USER` | `user` | 消息模型 | 用户消息状态 |
| `START` | `start` | 模型适配器 | 模型流开始，内容为空 |
| `MESSAGE_START` | `message.start` | 模型适配器 | 文本块开始 |
| `MESSAGE_DELTA` | `message.delta` | 模型适配器 | 文本增量 |
| `MESSAGE_END` | `message.end` | 模型适配器 | 文本块结束 |
| `THINKING_START` | `thinking.start` | 模型适配器 | thinking 整体开始 |
| `THINKING_ITEM_START` | `thinking.item.start` | 模型适配器 | thinking 子项开始 |
| `THINKING_ITEM_DELTA` | `thinking.item.delta` | 模型适配器 | thinking 子项增量 |
| `THINKING_ITEM_END` | `thinking.item.end` | 模型适配器 | thinking 子项结束，content 通常为 `\n` |
| `THINKING_END` | `thinking.end` | 模型适配器 | thinking 整体结束，返回完整内容 |
| `TOOL_CALLING` | `tool_calling` | Cloud AgentLoop | 返回工具调用消息与工具定义 |
| `TOOL_WAITING_APPROVED` | `tool_waiting_approved` | Local Loop | 工具需要人工审批 |
| `TOOL_RUNNING` | `tool_running` | Local Loop | 工具已获准并开始执行 |
| `TOOL_CALLED` | `tool_called` | Cloud 本地工具 / Local Loop | 工具执行结果消息状态 |
| `STOP` | `stop` | 模型适配器 | 本轮模型回复结束，可携带 usage |
| `ALL_MESSAGES` | `all_messages` | Cloud AgentLoop | 完整消息汇总，`summary=true` |
| `DONE` | `done` | Cloud AgentLoop | 本轮 AgentLoop 结束 |
| `ERROR` | `error` | Cloud / Local | 错误事件或错误消息状态 |

## 4. 普通文本回复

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
stop (完整文本、usage)
   │
   ▼
all_messages (summary=true)     (仅 enable_summary=true)
   │
   ▼
done
```

说明：

- `start` 由适配器在模型流开始时发送；
- `message.delta` 携带增量文本，客户端按消息 ID 累积；
- `message.end` 结束当前文本块；
- `stop` 表示本轮模型回复结束；
- `done` 表示 AgentLoop 本轮完整结束，Local Bridge 将其记录为该 `sub_id` 的终止状态，Loop 据此判断是否关闭 Cloud 连接；
- `enable_summary=false` 时跳过 `all_messages`，直接 `stop -> done`。

## 5. Thinking 回复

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
thinking.item.delta ──▶ ... ──▶ thinking.item.end
   │
   ▼
thinking.end
   │
   ▼
message.start ──▶ message.delta ──▶ message.end
   │
   ▼
stop / tool_calling
   │
   ▼
all_messages (summary=true)
   │
   ▼
done
```

- `thinking.item.end` 的 content 为换行符，用于分隔 thinking 子项；
- `thinking.end` 返回完整 thinking 内容；
- thinking 事件与最终文本事件通过消息 ID 和 `parent_message_id` 关联；
- 不同适配器可能省略部分空内容的边界事件。

## 6. 工具调用

### 6.1 Cloud 发起工具调用

```text
connected -> start -> thinking/message ...
   │
   ▼
tool_calling
   │
   ├─ location=local
   │    └─ Cloud 在本轮立即执行，结果放入 tool_call_messages（status=tool_called）
   │
   └─ location=remote
        └─ 工具定义放入 remote_tool_calls，返回 Local 执行
   │
   ▼
all_messages (summary=true)
   │
   ▼
done
```

`tool_calling` 事件字段：

```text
messages             = assistant 工具调用消息
tool_calls           = 全部工具调用
tool_call_messages   = Cloud 本地工具结果（可能为空）
remote_tool_calls    = 需要 Local 执行的工具调用
last_message_event   = "tool_calling"
sub_id               = 发起本次对话的 sub_id
session_id           = 当前会话 ID
```

### 6.2 Local Loop 处理 remote_tool_calls

```text
Cloud tool_calling(sub_id, session_id, remote_tool_calls)
   │
   ▼
Local AgentLoop worker
   ├─ 同步持久化 pending_tool_tasks
   │    (session_id, tool_id, tool_name, parent_message_id, user_token)
   └─ 调度 ToolRunner.execute_by_id()
          │
          ├─ 危险操作且非全托管且未审批
          │    -> 任务保持 pending/pending
          │    -> 下游发送 TOOL_WAITING_APPROVED
          │
          └─ 非危险或已批准
               -> 任务更新 approved/running
               -> 下游发送 TOOL_RUNNING
               -> 后台执行工具
                    ├─ 成功：run_status=success -> TOOL_CALLED
                    └─ 失败：run_status=failed -> TOOL_CALLED
```

工具状态事件由 Local Loop 生成并推送到对应 `sub_id` 的下游 SSE：

```text
tool_waiting_approved
  messages[0] = {
    role=tool,
    status=tool_waiting_approved,
    tool_call_id=...,
    approval_status=pending,
    run_status=pending
  }

tool_running
  approval_status=approved, run_status=running

tool_called
  approval_status=approved/rejected, run_status=success/failed
```

### 6.3 人工审批

```text
TOOL_WAITING_APPROVED
   │
   ▼
POST /api/tools/{session_id}/approved/{tool_id}
   ├─ approved=false
   │    -> 更新为 rejected/success
   │    -> AgentLoop.on_process_tool(...)
   │    -> 下游接收 TOOL_CALLED（approval_status=rejected）
   │    -> HTTP 返回工具拒绝结果
   │
   └─ approved=true
        -> 更新为 approved/running
        -> AgentLoop.on_process_tool(...)
        -> ToolRunner.execute_by_id()
        -> 下游接收 TOOL_RUNNING / TOOL_CALLED
```

### 6.4 工具结果回传与下一轮

Remote 工具结果由 Local AgentLoop 自动回传给 Cloud，Web 端不再负责提交工具结果：

```text
Local ToolRunner 后台执行完成
   │
   ▼
AgentLoop._route_tool_completed()
   ├─ 按 parent_message_id 查询本轮工具结果
   ├─ 检查全部工具是否都已进入终态
   ├─ 构造 tool 消息：
   │    role=tool
   │    status=tool_called
   │    tool_call_id=...
   │    parent_message_id=...
   │    content=...
   │    approval_status=...
   │    run_status=...
   └─ 全部完成后调用 on_send_messages(
         loop_config, session_config, messages=tool_messages
      )
        └─ cloud_client.events.submit(sub_id, session_id, body, headers)
   │
   ▼
Cloud 再次调用模型
   │
   ▼
新的 start/message/thinking/stop 事件
   │
   ▼
all_messages -> done
```

同一轮存在多个工具时，Local AgentLoop 会等待同一个 `parent_message_id` 下的所有工具完成/拒绝后，一次性提交本轮工具结果并续跑 Cloud；同一批提交会按 `(sub_id, parent_message_id)` 去重。

### 6.5 工具调用链检查

Cloud 在保存、加载历史消息以及提交下一轮模型请求前，会通过 `complete_tool_messages(messages, provider)` 修复消息中的工具调用链：

```text
1. 去除孤立 TOOL 消息（没有对应 assistant TOOL_CALLING）
2. 同一 tool_call_id 只保留第一条工具结果
3. 检查每个 assistant.tool_calls 是否都有终态结果
     run_status 为 success/failed 才视为完成
     缺失或未完成时补齐失败的 TOOL 消息：
       status = tool_called
       approval_status = rejected
       run_status = failed
       content = "Tool 'xxx' result missing" 或 "incomplete status: ..."
4. 按 assistant.tool_calls 声明顺序重排对应的 TOOL 消息
```

修复后的消息用于构造 `ModelRequest`，并在本地保存历史发生补齐时更新会话消息版本。系统提示词会在此之后注入，并按角色提示、文件说明、异常处理提示的顺序放在消息开头。

### 6.6 Local 工具轮次上限

Local AgentLoop 通过 `SubLoopConfig.max_turn_count` 限制单次消息的工具轮次，默认 `10`，来自 `GlobalConfig.max_turn_count`（配置项 `max_turn_count`，环境变量 `LOONG_MAX_TURN_COUNT`）。

```text
每收到一个 TOOL_CALLING
  -> 根据 parent_message_id 累计 current_turn

current_turn <= max_turn_count
  -> 正常调用 ToolRunner.execute_by_id()

current_turn > max_turn_count
  -> worker.phase = ERROR
  -> 跳过工具真实执行，调用 execute_skip_by_id()
  -> 工具结果写入 rejected/failed
  -> reason = "Exceeded the maximum number of turns {max_turn_count}."
```

轮次超限时，工具结果仍按 `TOOL_CALLED` 状态回传并参与本批工具结果提交，避免 Cloud 侧消息链缺少对应结果。

## 7. enable_summary 与 DONE

```text
enable_summary=true (默认)
  模型流事件
    -> all_messages (summary=true)
    -> done

enable_summary=false
  模型流事件
    -> done
```

- `all_messages` 是完整消息汇总，不是单独的消息增量；
- `done` 是本轮 AgentLoop 的结束标志；
- Local Bridge 收到 `done`/`error` 后记录该 `sub_id` 的终止状态，Loop 在没有活跃 worker 和待处理工具后执行连接关闭流程；
- Local Bridge 在所有活跃订阅终止、无运行中 worker、无待处理工具后，经过关闭宽限期才会关闭底层 Cloud SSE 连接。

## 8. 异常流程

### 8.1 Cloud AgentLoop 内部异常

```text
ERROR
  error=true
  sub_id=...
  session_id=...
  messages=[错误 assistant 消息]
```

### 8.2 _run_dialogue 捕获异常

```text
1. 发送 ERROR 事件（error=false，messages 带错误文本）
2. 发送 STOP 事件（error=true，messages 带错误文本）
3. 清理本轮任务
```

### 8.3 Local Bridge 连接异常

```text
Cloud 订阅/读取异常
  -> 按重连策略重试（默认最多 3 次重连）
  -> 重连期间保持本地 downstream 可用
  -> 超过重试次数：停止重连并记录错误
  -> submit 前的 ensure_connected 抛出 CloudSSEConnectionError
  -> Local 提交接口返回“SSE连接失败”
```

当 Cloud 连接关闭后，Local Bridge 会进入本地心跳阶段，按 `heartbeat_interval` 向对应下游发送心跳事件，避免浏览器 SSE 被误判为失效。

## 9. 心跳与连接关闭

```text
Cloud SSE
  ├─ 每 5 秒无业务消息：heartbeat
  ├─ client_id 断开：取消 stream task / 清理 EventSession
  └─ 同一 tenant + user + client_id 重复建连：409

Local Bridge
  ├─ connected / heartbeat：向上游 Loop 和所有下游订阅广播
  ├─ 带 sub_id 的业务事件：只发给对应 sub_id 的下游订阅
  ├─ TOOL_CALLING：广播给对应 sub_id 的 Loop worker 处理
  ├─ DONE / ERROR：标记 sub_id 已终止
  └─ 连接关闭由 AgentLoop 在满足条件并经过宽限期后调用
```

## 10. 状态机总图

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
                 └────────┬─────────┘
                          │
                          ▼
                     ┌──────────┐
                     │   done   │
                     └──────────┘

本地工具状态（Local Loop 额外产出）：

tool_calling
  ├─ pending 审核 -> tool_waiting_approved
  ├─ approved/running -> tool_running
  └─ success/failed -> tool_called
```

空闲时：

```text
任意等待状态 -> heartbeat
```

异常时：

```text
任意处理状态 -> error
                -> 内部异常可直接 error(error=true)
                -> _run_dialogue 捕获异常时 error -> stop(error=true)
```

## 11. 事件字段

```text
LoopEvent
  ├─ client_id
  ├─ sub_id
  ├─ session_id
  ├─ error
  ├─ summary
  ├─ last_message_event
  ├─ time
  ├─ messages
  ├─ tool_call_messages
  ├─ tool_calls
  └─ remote_tool_calls
```

`SSE 帧格式`：

```text
event: <last_message_event>
data: <LoopEvent JSON>

```

## 12. 最终消息保存

Cloud `HeartbeatStreamingResponse` 在发送以下事件时触发消息保存：

```text
stop
tool_calling
thinking.end
error
```

处理流程：

```text
save_stop_message(event)
  -> session_store.get_by_session_id(...)
  -> message_store.add_message(...)
```

- 保存任务由后台队列按顺序执行；
- SSE 连接关闭前会等待已提交的保存任务完成；
- `save_contexts` 使用后移除，重复事件不会重复保存；
- Local 侧在收到 `tool_calling` 时同步持久化 `pending_tool_tasks`，再派发工具执行。

## 13. 前端处理建议

```text
connected                -> 保持连接
heartbeat                -> 忽略/更新活跃时间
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
tool_waiting_approved    -> 展示待审批工具并启用审批按钮
tool_running             -> 展示工具执行中
tool_called              -> 展示工具结果；Local AgentLoop 自动回传并续跑下一轮
stop                     -> 当前模型回复结束
all_messages             -> 完整汇总
done                     -> 本轮 Loop 结束
error=true               -> 显示错误并停止加载
```

用户主动停止生成时，Web 调用 `POST /api/cloud/sse/{session_id}/stop`；随后仍以服务端返回的 `stop`（或错误场景的 `error`）事件作为界面状态结束依据。

## 14. 当前限制

- `all_messages` 仅在 `enable_summary=true` 时产生，客户端不应假设其必达；
- thinking 的边界事件可能因适配器不同而缺失；
- `THINKING_ITEM_END` 只返回换行符，客户端应保留已累积的 thinking 内容；
- 一次 Cloud SSE 连接可以复用多个 `sub_id`/`session_id`，但只能单 worker 进程内分发，不支持跨进程共享；
- 工具状态事件（`tool_waiting_approved`、`tool_running`、`tool_called`）由 Local Loop 产生并推送下游，不等同于 Cloud 模型适配器的原始事件；
- 多个工具调用必须全部完成/拒绝后再提交下一轮 Cloud 请求。
