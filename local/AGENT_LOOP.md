# Local AgentLoop 架构

AgentLoop 位于 `local/src/loong_local/loop`，负责管理一条 Cloud SSE 连接、按 `sub_id` 分发事件、驱动 SubLoopWorker、协调本地工具执行与工具结果回传。

## 1. 架构

```text
                         ┌──────────────────────────────┐
                         │        Cloud Service         │
                         │  LLM / SSE / 消息持久化       │
                         └───────────────┬──────────────┘
                                         │
                         单条 client_id SSE 连接
                                         │
                         ┌───────────────▼──────────────┐
                         │      CloudSSEBridge          │
                         │  读取 SSE -> 单一 stream 队列  │
                         └───────────────┬──────────────┘
                                         │
                         ┌───────────────▼──────────────┐
                         │          AgentLoop           │
                         │  stream pump / 事件分发        │
                         │  worker 绑定 / 心跳 / 自动关连  │
                         └───────┬──────────────┬───────┘
                                 │              │
                   按 sub_id 分发│              │
                                ▼              ▼
                     ┌──────────────────┐  ┌──────────────────┐
                     │ SubLoopWorker A  │  │ SubLoopWorker N  │
                     │ 下游事件队列      │  │ 下游事件队列      │
                     └────────┬─────────┘  └────────┬─────────┘
                              │ pull_event            │
                              ▼                       ▼
                     ┌──────────────────┐   Web/客户端 SSE
                     │   ToolRunner     │
                     │ 准入 / 审批分流   │
                     └────────┬─────────┘
                              ▼
                     ┌──────────────────┐
                     │ ToolExecutor     │
                     │ 执行本地工具      │
                     └────────┬─────────┘
                              ▼
                     ┌──────────────────┐
                     │ pending_tool_tasks│
                     └──────────────────┘
```

### 核心组件

| 组件 | 文件 | 职责 |
| --- | --- | --- |
| `CloudSSEBridge` | `loop/brige/cloud_sse_bridge.py` | 建立并读取单条 Cloud SSE 连接，将 `LoopEvent` 写入 `SSESubscription` stream；提供 `start()` / `close()` / `subscribe()` |
| `SSESubscription` | `loop/brige/sse_event.py` | Cloud SSE 的异步事件队列，供 AgentLoop stream pump 消费 |
| `AgentLoop` | `loop/agent_loop.py` | 管理 bridge、worker 绑定、事件分发、心跳、延迟关连、消息提交、工具审批恢复与工具结果回传 |
| `SubLoopWorker` | `loop/sub_loop_worker.py` | 每个 `sub_id` 的状态和下游队列；接收事件、持久化/派发工具调用、执行回合计数并生成工具状态事件 |
| `ToolRunner` | `loop/tool/tool_runner.py` | 工具准入、危险审批分流、后台执行去重、状态回写和完成回调 |
| `ToolExecutor` | `tools/tool_executor.py` | 执行已准入的本地工具 |
| `PendingToolTaskService` | `service/pending_tool_task_service.py` | 持久化及查询 `pending_tool_tasks` |
| API 构造辅助 | `api/base.py` | `build_subLoopConfig()` / `build_subLoopSessionConfig()` 统一组装 Loop 配置 |

### 配置对象

```text
SubLoopConfig（每个 sub_id）
  sub_id
  user_token
  headers
  connect_timeout
  poll_timeout
  heartbeat_interval
  max_turn_count（默认 10，来自 GlobalConfig.max_turn_count）

SubLoopSessionConfig（每个会话/模型配置）
  tenant_id / user_id / session_id / workspace_id
  parent_message_id
  provider / model / temperature / url / api_key / thinking_level
  tools
  enable_summary

SubLoopState
  client_id
  sub_id
  connected（默认 true）
  phase（idle / running / waiting_approval / done / error）
  pending_tool_ids
  last_event
  error
```

`max_turn_count` 用于限制单次消息的工具调用轮次，默认 `10`；可通过本地 YAML 的 `max_turn_count` 或环境变量 `LOONG_MAX_TURN_COUNT` 配置。

### 应用装配

```text
app.py
  ├─ 创建 CloudClient
  ├─ 创建 ToolExecutor
  ├─ 创建 AgentLoop(
  │      client_id,
  │      cloud_client,
  │      executor,
  │      pending_tool_task_service,
  │      session_config_service,
  │  )
  │    └─ 内部创建 CloudSSEBridge 和 ToolRunner
  ├─ lifespan 启动：await agent_loop.start()
  └─ lifespan 关闭：await agent_loop.stop()
```

## 2. 触发流程

### 2.1 Web 建立本地 SSE

```text
Web
  │ GET /api/cloud/sse/subscribe
  ▼
proxy_sse_api.subscribe
  ├─ loop_config = build_subLoopConfig(session_context, max_turn_count)
  ├─ worker = await agent_loop.bind_worker(config=loop_config)
  ├─ 返回 connected SSE 事件（带 sub_id）
  └─ 循环调用 worker.pull_event()
       └─ 将下游事件写入浏览器 StreamingResponse
```

连接断开时：

```text
proxy_sse_api finally
  ├─ worker.mark_disconnected("stream closed")
  ├─ 延迟 10 秒
  ├─ 如果该 sub_id 仍绑定同一个 worker 且 worker.state.connected 仍为 false
  │    ├─ await agent_loop.unbind_worker(sub_id)
  │    └─ await worker.stop()
  └─ 否则保留 worker
```

这一过程只绑定 worker 和读取下游队列，不建立 Cloud SSE 连接。

### 2.2 提交消息

```text
Web
  │ POST /api/cloud/session/{session_id}/message
  ▼
proxy_message_api.submit_message
  ├─ 读取供应商配置、模型参数、工具定义
  ├─ 组装 loop_config / session_config
  ├─ await agent_loop.bind_worker(config=loop_config, session_config=session_config)
  └─ await agent_loop.submit_message(
         sub_id=sub_id,
         session_config=session_config,
         messages=body.messages,
         retry_flag=False,
     )
         ├─ 查找已绑定的 worker
         ├─ bridge_connected 为 false
         │    └─ _start_bridge(worker.config.headers)
         │         ├─ bridge.start(headers) 建立 Cloud SSE
         │         └─ 绑定 bridge stream 并启动 _pump_bridge_stream()
         ├─ 构造 AddMessageRequest（含 tools、LLM 参数、消息）
         └─ cloud_client.events.submit(sub_id, session_id, body, headers)
```

`submit_message` 要求 `sub_id` 已有绑定的 worker；未绑定时抛出 `ValueError("worker not bound: ...")`。`retry_flag=True` 时调用 `cloud_client.events.retry()`。

### 2.3 Cloud SSE 事件分发

```text
Cloud SSE
  │
  ▼
CloudSSEBridge._read_stream_loop()
  └─ 解析 data 帧 -> response_aiter_text 逐 chunk 解析 -> LoopEvent
       └─ 写入 bridge 内部 SSESubscription stream
  │
  ▼
AgentLoop._pump_bridge_stream()
  ├─ bridge stream get() 取事件
  ├─ _on_bridge_event(event)
  │    ├─ HEARTBEAT -> 忽略关闭任务处理
  │    ├─ DONE / ERROR -> 调度延迟自动关闭 bridge 的任务
  │    └─ 其他非心跳事件 -> 取消尚未触发的自动关闭任务
  └─ _dispatch_event(event)
       ├─ event.sub_id 有值
       │    └─ 仅交给 _workers[sub_id] 对应 worker.handle_event(event)
       └─ event.sub_id 为空（连接级事件）
            └─ 交给所有未关闭 worker.handle_event(event)
```

`SubLoopWorker.handle_event(event)`：

```text
  ├─ 校验 sub_id（有值时必须匹配自身 sub_id）
  ├─ 把事件写入 worker 下游队列
  ├─ phase 从 IDLE -> RUNNING
  ├─ 更新 last_event
  ├─ TOOL_CALLING
  │    ├─ _persist_tool_calls(event)
  │    └─ 持久化成功后 _spawn_tool_dispatch(event)
  └─ DONE / ERROR 更新 phase 与 error
```

### 2.4 心跳与自动关连

```text
AgentLoop.bind_worker()
  └─ _ensure_heartbeat_task()
       └─ 存在活跃 worker 时启动 _heartbeat_loop()
            └─ 每 heartbeat_interval（默认 5s）
                 ├─ 若 _bridge_stream 已绑定，跳过本地心跳
                 ├─ 否则向每个未关闭 worker 写入 downstream heartbeat
                 └─ 没有活跃 worker 时结束
```

Cloud SSE 自动关连：

```text
收到 DONE / ERROR
  -> _schedule_close_bridge_task()
  -> 等待（默认 60s）
  -> 期间收到新的非 HEARTBEAT 事件
       -> 取消待关闭任务
  -> 超时仍连接
       -> _close_bridge()
            ├─ 解绑并取消 bridge stream pump
            └─ bridge.close() 关闭响应和 stream 队列
```

`_close_bridge()` 只关闭 bridge 连接，不设置 AgentLoop 的 `_stop_event`，后续仍可重新提交消息重新建立连接。`unbind_worker` 在最后一个活跃 worker 被移除时会取消心跳任务。

### 2.5 接收 TOOL_CALLING

```text
SubLoopWorker.handle_event(TOOL_CALLING)
  ├─ _persist_tool_calls(event)
  │    └─ PendingToolTaskService.save_pending_task(
  │           tool_id, session_id, tool_name, request_data,
  │           parent_message_id, user_token,
  │           approval_status=pending, run_status=pending
  │       )
  └─ 持久化成功
       └─ 后台 _dispatch_tool_calls(event)
```

`_dispatch_tool_calls` 根据 `tool_calling` 消息的 `parent_message_id` 维护 `_message_turns`：

```text
首轮（last_message.parent_message_id 为空）
  -> _message_turns.clear()
  -> current_turn = 1
  -> 记录当前 assistant 消息 id

后续轮次
  -> previous_turn = _message_turns.get(parent_message_id, 1)
  -> current_turn = previous_turn + 1
  -> 更新 _message_turns[parent_message_id]
```

### 2.6 工具准入、审批与执行

```text
ToolRunner.execute_by_id(session_id, tool_id, sub_id, user_token)
  ├─ 读取 pending_tool_tasks
  ├─ 终态或 rejected 直接返回已有快照
  ├─ 非危险 / 全托管 / 已批准
  │    ├─ 更新 approved/running
  │    ├─ 后台执行并去重
  │    └─ 返回 running 快照
  └─ 危险且非全托管且未批准
       ├─ 更新 pending/pending
       └─ 返回等待审批快照
```

ToolRunner 结果交给 `SubLoopWorker.on_publish_tool_event(result)`：

```text
approval_status=pending + run_status=pending
  -> TOOL_WAITING_APPROVED
approval_status=approved + run_status=running
  -> TOOL_RUNNING
approval_status=approved/rejected + run_status=success/failed
  -> TOOL_CALLED
```

结果同时更新 worker 的：

```text
pending_tool_ids
phase：
  PENDING/PENDING      -> WAITING_APPROVAL
  approved/running     -> RUNNING
  success/failed       -> 移除 pending_tool_id，若没有待审批项则回到 RUNNING
```

事件通过 `build_tool_result_event()` 生成 `LoopEvent`，写入 `worker._downstream_queue`，等待 Web 调用 `worker.pull_event()` 读取。

工具轮次限制：

```text
current_turn > max_turn_count
  -> worker.phase = ERROR
  -> worker.error = "Exceeded the maximum number of turns."
  -> 对每个 tool_call 调用 ToolRunner.execute_skip_by_id(...)
       -> approval_status=rejected
       -> run_status=failed
       -> content="Exceeded the maximum number of turns {max_turn_count}."
  -> 跳过工具实际执行
```

### 2.7 人工审批

```text
Web 收到 TOOL_WAITING_APPROVED
  │
  ▼
POST /api/tools/{session_id}/approved/{tool_id}
  ├─ 更新 pending_tool_tasks 的 approval_status / run_status
  └─ await agent_loop.on_process_tool(
         session_id, tool_id, loop_config, session_config
     )
```

`on_process_tool` 流程：

```text
  ├─ worker = await bind_worker(loop_config, session_config)
  ├─ 如果 bridge 未连接 -> _start_bridge(headers)
  ├─ result = await runner.execute_by_id(...)
  ├─ result 存在
  │    ├─ worker.on_publish_tool_event(result)
  │    └─ 如果 result.approval_status == REJECTED
  │         └─ _try_send_tool_done_message(sub_id, result)
  └─ 如果 approved/running：
       └─ 后台执行完成回调 -> _route_tool_completed(...)
```

拒绝分支会立即推进工具结果回传；批准分支由后台任务完成回调继续推进。

### 2.8 工具结果自动回传 Cloud

```text
ToolRunner 后台任务完成
  -> on_completed(sub_id, result)
       └─ AgentLoop._route_tool_completed(sub_id, result)
            ├─ worker.on_publish_tool_event(result)
            │    └─ 下游接收 TOOL_CALLED
            └─ _try_send_tool_done_message(sub_id, result)
                 ├─ 查询同一 parent_message_id 下全部 pending_tool_tasks
                 ├─ 只有全部 satisfied（run_status in success/failed）才继续
                 ├─ 构造 tool 消息（role=tool, status=tool_called）
                 └─ submit_message(
                        sub_id, session_config, messages=tool_messages
                    )
                      └─ cloud_client.events.submit(...)
```

同一工具的后台执行由 ToolRunner 按 `(session_id, tool_id)` 维护运行任务并去重；工具结果消息会带上 `approval_status` / `run_status` 供 Cloud 侧工具链检查。

`on_tool_miss` 用于重试时把已有的工具结果重新推送到 worker 下游队列：

```text
proxy_message_api.retry_message
  -> 对 pending/rejected 的缺失结果做失败补齐并更新任务
  -> agent_loop.on_tool_miss(loop_config, session_config, tool_results)
       ├─ bind_worker(...)
       ├─ bridge 未连接则 _start_bridge(...)
       └─ worker.on_publish_tool_event(result)
```

### 2.9 停止生成

```text
Web 点击停止
  │ POST /api/cloud/sse/{session_id}/stop
  ▼
proxy_sse_api.stop
  └─ agent_loop.stop_sub_event(sub_id, session_id)
       ├─ 查找绑定 worker
       └─ cloud_client.events.stop(
              session_id,
              headers=worker.config.headers,
          )
            └─ POST /api/events/chat/{session_id}/stop
                 └─ channel.session_stop[session_id] = True
```

`stop_sub_event` 只发送停止控制请求，不解除 worker 绑定，也不主动关闭 bridge；Cloud 停止当前模型流并通过 SSE 返回 `STOP`。

### 2.10 服务关闭

```text
app lifespan finally
  └─ await agent_loop.stop()
       ├─ _stop_event.set()
       ├─ 取消自动关连任务
       ├─ 停止 AgentLoop 心跳任务
       ├─ runner.cancel_all()
       ├─ 清空 _workers
       └─ _close_bridge()
            ├─ 取消 bridge stream pump
            └─ bridge.close()
```

## 3. AgentLoop 公共方法交互流程

### 3.1 方法调用关系

| 公共方法 | 调用方 | 主要参与者 |
| --- | --- | --- |
| `start()` | app lifespan 启动 | `_stop_event` |
| `stop()` | app lifespan 关闭 | runner、workers、bridge |
| `bind_worker(config, session_config=None)` | `proxy_sse_api.subscribe`、`proxy_message_api`、`on_process_tool`、`on_tool_miss` | worker、心跳 |
| `unbind_worker(sub_id)` | `proxy_sse_api` 断开后的延迟清理 | worker、心跳 |
| `submit_message(...)` | `proxy_message_api.submit_message` / `retry_message`、工具结果自动回传 | bridge、Cloud events.submit/retry |
| `stop_sub_event(sub_id, session_id)` | `proxy_sse_api.stop` | Cloud events.stop |
| `on_process_tool(...)` | `tool_handler_api` 审批接口 | worker、bridge、ToolRunner |
| `on_tool_miss(...)` | `proxy_message_api.retry_message` | worker、bridge、工具状态事件 |
| `is_stopped`（属性） | 运行时状态查询 | `_stop_event` |
| `bridge_connected`（属性） | 提交/审批/分发前检查 | bridge |

### 3.2 start / stop

```text
start()
  └─ _stop_event.clear()

stop()
  ├─ _stop_event.set()
  ├─ 取消自动关连任务
  ├─ 停止心跳任务
  ├─ runner.cancel_all()
  ├─ _workers.clear()
  └─ _close_bridge()
       ├─ 取消 bridge stream pump
       └─ bridge.close()
```

`start()` 只恢复 AgentLoop 的运行标记，不主动连接 Cloud。`stop()` 是本地服务退出流程，会取消运行中的工具任务并关闭 bridge。

### 3.3 bind_worker

```text
bind_worker(*, config, session_config=None) -> SubLoopWorker
  ├─ 校验 sub_id 非空
  ├─ 获取 _worker_lock
  ├─ 已存在同 sub_id worker
  │    ├─ mark_connected()
  │    ├─ 更新 config.headers
  │    ├─ session_config 存在时 set_session_config()
  │    └─ 返回原 worker
  └─ 创建 SubLoopWorker
       ├─ 传入 client_id、runner、config、session_config、pending_tool_task_service
       ├─ mark_connected()
       ├─ 保存到 _workers[sub_id]
       ├─ _ensure_heartbeat_task()
       └─ 返回 worker
```

### 3.4 unbind_worker

```text
unbind_worker(sub_id) -> SubLoopWorker | None
  ├─ 获取 _worker_lock
  ├─ _workers.pop(sub_id)
  ├─ 若已无活跃 worker -> _cancel_heartbeat_task()
  └─ 返回被移除的 worker
```

`proxy_sse_api` 在 Web SSE 断开后会延迟 10 秒确认 worker 仍未重新连接，再调用 `unbind_worker()` 与 `worker.stop()`。

### 3.5 submit_message

```text
submit_message(*, sub_id, session_config, messages, retry_flag=False) -> BaseResponse
  ├─ 检查 AgentLoop 未停止
  ├─ 从 _workers 获取已绑定 worker，缺失则抛出 ValueError
  ├─ bridge_connected 为 false -> _start_bridge(headers)
  │    └─ bridge.start(headers) + _bind_bridge_stream()
  ├─ 构造 AddMessageRequest
  └─ retry_flag
       ├─ true  -> cloud_client.events.retry(sub_id, session_id, body, headers)
       └─ false -> cloud_client.events.submit(sub_id, session_id, body, headers)
```

### 3.6 on_process_tool

```text
on_process_tool(*, session_id, tool_id, loop_config, session_config)
  ├─ bind_worker(config=loop_config, session_config=session_config)
  ├─ bridge 未连接 -> _start_bridge(loop_config.headers)
  ├─ result = await runner.execute_by_id(session_id, tool_id, sub_id, user_token)
  ├─ result 存在
  │    ├─ worker.on_publish_tool_event(result)
  │    └─ result.approval_status == REJECTED
  │         -> _try_send_tool_done_message(sub_id, result)
  └─ approved/running 的后台完成稍后进入 _route_tool_completed()
```

### 3.7 on_tool_miss

```text
on_tool_miss(*, loop_config, session_config, tool_results)
  ├─ bind_worker(config=loop_config, session_config=session_config)
  ├─ bridge 未连接 -> _start_bridge(loop_config.headers)
  └─ 对每个 result
       └─ worker.on_publish_tool_event(result)
```

### 3.8 stop_sub_event

```text
stop_sub_event(sub_id, session_id) -> BaseResponse | None
  ├─ 查找 _workers[sub_id]
  │    └─ 不存在 -> raise ValueError("work not start")
  └─ cloud_client.events.stop(
         session_id,
         headers=worker.config.headers,
     )
```

只向 Cloud 发送停止请求，不停止worker、不关闭 bridge。
