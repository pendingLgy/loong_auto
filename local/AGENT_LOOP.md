# Local AgentLoop 架构

AgentLoop 位于 `local/src/loong_local/loop`，负责在一条 Cloud SSE 连接上按 `sub_id` 分发对话事件，并协调本地工具任务的持久化、审批、执行、结果回传和停止控制。

## 1. 架构

```text
                        ┌──────────────────────────────┐
                        │        Cloud Service         │
                        │  LLM / SSE / 消息持久化       │
                        └───────────────┬──────────────┘
                                        │
                        一条 client_id SSE 连接
                                        │
                        ┌───────────────▼──────────────┐
                        │      CloudSSEBridge          │
                        │ 上下游订阅 / 事件分流          │
                        │ 重连 / 心跳 / 终止状态         │
                        └───────┬──────────────┬───────┘
                                │              │
                    upstream    │              │ downstream
                                ▼              ▼
                     ┌──────────────────┐  ┌──────────────────┐
                     │ _SubLoopWorker   │  │ Browser SSE      │
                     │ (按 sub_id)      │  │ consumer         │
                     └────────┬─────────┘  └──────────────────┘
                              │
                              │ TOOL_CALLING
                              ▼
                     ┌──────────────────┐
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

               工具结果由 AgentLoop 自动提交回 Cloud
```

### 核心组件

| 组件 | 文件 | 职责 |
| --- | --- | --- |
| `CloudSSEBridge` | `loop/brige/cloud_sse_bridge.py` | 维护单条 Cloud SSE 连接及各 `sub_id` 上下游订阅，负责重连、心跳、事件分流和终止状态 |
| `SSESubscription` | `loop/brige/sse_event.py` | 单个上游/下游订阅的异步事件队列 |
| `_SubLoopWorker` | `loop/agent_loop.py` | 每个 `sub_id` 的消费循环、工具持久化与派发、心跳、协议事件推送和回合计数 |
| `ToolRunner` | `loop/tool/tool_runner.py` | 工具准入、危险审批分流、后台执行去重、状态回写、完成回调 |
| `AgentLoop` | `loop/agent_loop.py` | 管理 worker、Cloud 连接、消息提交、审批恢复、工具结果回传和关闭监控 |
| `ToolExecutor` | `tools/tool_executor.py` | 执行已准入的工具 |
| `PendingToolTaskService` | `service/pending_tool_task_service.py` | 持久化与查询 `pending_tool_tasks` |

### 配置对象

```text
SubLoopConfig
  sub_id
  user_token
  headers
  connect_timeout / poll_timeout / heartbeat_interval
  pause_on_approval
  max_turn_count（默认 10，来自 GlobalConfig.max_turn_count）

SubLoopSessionConfig
  tenant_id / user_id / session_id / workspace_id
  parent_message_id
  provider / model / temperature / url / api_key / thinking_level
  tools
  enable_summary
```

`SubLoopState` 保存运行时状态：`client_id`、`sub_id`、`phase`、`pending_tool_ids`、`last_event`、`error`。

### 应用装配

```text
app.py
  ├─ 创建 CloudSSEBridge(cloud_client, client_id)
  ├─ 创建 ToolExecutor
  ├─ 创建 AgentLoop(
  │      bridge,
  │      executor,
  │      pending_tool_task_service,
  │      session_config_service,
  │      cloud_client,
  │  )
  └─ 挂载到 app.state.agent_loop

SessionContext
  └─ agent_loop
```

## 2. 触发流程

### 2.1 Web 建立本地 SSE

```text
Web
  │ GET /api/cloud/sse/subscribe
  ▼
local proxy_sse_api.subscribe
  ├─ 读取 GlobalConfig.max_turn_count
  ├─ agent_loop.start_sub(SubLoopConfig(
  │      sub_id=session_context.sub_id,
  │      user_token=user_token,
  │      headers=...,
  │      pause_on_approval=True,
  │      max_turn_count=...,
  │  ))
  ├─ downstream = bridge.subscribe_downstream(sub_id)
  ├─ 输出 connected SSE 事件
  └─ 持续读取 downstream 队列并推送给浏览器
```

Web 断开 SSE 后，`proxy_sse_api` 在 `finally` 中调用 `agent_loop.stop_sub(sub_id)` 回收该 `sub_id` 的 worker 和订阅。该步骤不建立 Cloud SSE 连接。

### 2.2 提交消息

```text
Web
  │ POST /api/cloud/session/{session_id}/message
  ▼
proxy_message_api.submit_message
  ├─ 读取供应商配置
  ├─ 组装工具定义、SubLoopConfig 和 SubLoopSessionConfig
  └─ agent_loop.on_send_messages(
        loop_config, session_config, messages
     )
       ├─ _get_sub_worker()
       │    ├─ start_sub(config, session_config)
       │    ├─ bridge.ensure_connected(sub_id, headers, timeout)
       │    └─ worker.set_session_config(session_config)
       └─ cloud_client.events.submit(sub_id, session_id, body, headers)
```

Cloud SSE 连接在首次提交消息时按需建立。工具结果续跑也通过 `on_send_messages()` 构造 `AddMessageRequest` 并提交 Cloud；重试场景传入 `retry_flag=True`，调用 `cloud_client.events.retry(...)`。

### 2.3 接收 TOOL_CALLING 与工具轮次限制

```text
Cloud SSE TOOL_CALLING（带 sub_id、session_id、remote_tool_calls）
  │
  ▼
CloudSSEBridge._handle_event
  ├─ 广播给对应 sub_id 的 upstream worker
  └─ 同时转发给对应 sub_id 的 downstream Web 订阅
  │
  ▼
_SubLoopWorker._handle_event
  ├─ _persist_tool_calls(event)
  │    └─ PendingToolTaskService.save_pending_task(...)
  └─ _spawn_tool_dispatch(event)
       └─ 后台逐个 ToolRunner.execute_by_id(...)
```

`_dispatch_tool_calls()` 根据 `tool_calling` 消息的 `parent_message_id` 维护 `_message_turns`，统计当前消息的工具轮次：

```text
current_turn <= max_turn_count
  -> ToolRunner.execute_by_id(...)

current_turn > max_turn_count
  -> worker.phase = ERROR
  -> state.error = "Exceeded the maximum number of turns."
  -> ToolRunner.execute_skip_by_id(...)
       将工具标记为 rejected/failed
       content = "Exceeded the maximum number of turns {max_turn_count}."
  -> 跳过其余工具的实际执行
```

`max_turn_count` 来自 `local` 全局配置，默认 `10`，可通过 `LOONG_MAX_TURN_COUNT` 或 YAML 的 `max_turn_count` 配置。

### 2.4 工具准入、审批与执行

```text
ToolRunner.execute_by_id(session_id, tool_id, sub_id, user_token)
  ├─ 读取 pending_tool_tasks
  ├─ 加载 session config
  ├─ ToolExecutor.inspect()
  ├─ 危险操作且非全托管且未批准
  │    ├─ 更新 pending/pending
  │    └─ 返回 TOOL_WAITING_APPROVED 所需快照
  └─ 允许执行
       ├─ 更新 approved/running
       ├─ 返回 TOOL_RUNNING 所需快照
       └─ 后台 submit() 执行工具
```

工具状态通过三类 downstream 事件区分：

```text
TOOL_WAITING_APPROVED -> approval_status=pending, run_status=pending
TOOL_RUNNING          -> approval_status=approved, run_status=running
TOOL_CALLED           -> run_status=success/failed
```

事件由 `worker._on_publish_tool_result(result)` 构造并通过 `bridge.publish_downstream(sub_id, event)` 推送 Web。

### 2.5 人工审批

```text
Web 收到 TOOL_WAITING_APPROVED
  │
  ▼
POST /api/tools/{session_id}/approved/{tool_id}
  ├─ 更新 pending_tool_tasks 的 approval_status / run_status
  └─ agent_loop.on_process_tool(
         session_id, tool_id, loop_config, session_config
     )
         │
         ▼
    _get_sub_worker(loop_config, session_config)
      ├─ 确保 worker 运行
      ├─ bridge.ensure_connected(...)
      ├─ worker.set_session_config(session_config)
      └─ 创建后台任务 _run_approval_completed(...)
           ├─ runner.execute_by_id(...)
           └─ _route_tool_completed(sub_id, result)
```

批准和拒绝都会触发 `on_process_tool()`；拒绝时任务状态先更新为 `rejected/success`，后续仍会发布 `TOOL_CALLED` 并参与批量回传。

### 2.6 工具结果自动回传 Cloud

```text
ToolRunner 后台任务完成
  │
  ▼
AgentLoop._route_tool_completed(sub_id, result)
  ├─ _try_send_tool_done_message(result, session_id, worker)
  │    ├─ 查询同一 parent_message_id 下全部 pending_tool_tasks
  │    ├─ 只有全部进入 success/failed 才继续
  │    ├─ 构造 tool 消息（status=TOOL_CALLED）
  │    ├─ 按 (sub_id, parent_message_id) 批次去重
  │    └─ on_send_messages(
  │           loop_config, session_config, messages=tool_messages
  │       )
  │         └─ cloud_client.events.submit(sub_id, session_id, body, headers)
  └─ worker._on_publish_tool_result(result)
       └─ 推送 TOOL_CALLED 到 downstream
```

提交工具结果时，`AddMessageRequest` 会携带当前会话的 `tools` 和模型配置。Web 端只消费 SSE 工具状态，不再负责提交工具结果。

### 2.7 用户停止生成

```text
Web 点击停止
  │ POST /api/cloud/sse/{session_id}/stop
  ▼
proxy_sse_api.stop
  └─ agent_loop.stop_sub_event(sub_id, session_id)
       ├─ 查找 sub_id 对应的 worker
       └─ cloud_client.events.stop(session_id, headers=worker.config.headers)
            └─ POST /api/events/chat/{session_id}/stop
                 └─ 设置 Cloud 当前会话的 session_stop[session_id] = True
```

Cloud 对话循环检测到 `session_stop` 后调用 `executor.stop_sse()`，模型适配器停止当前流并输出停止事件：

- `STOP` 消息内容为已收集的文本；
- 没有已收集文本时，`content` 为空字符串，不再写入占位文本；
- 客户端收到 `STOP` 后结束当前回复块的等待状态。

### 2.8 回合结束与连接关闭

```text
Cloud SSE DONE / ERROR（带 sub_id）
  │
  ▼
CloudSSEBridge
  ├─ 转发 downstream
  └─ 记录该 sub_id 终止状态
  │
  ▼
AgentLoop._monitor_bridge_close()
  ├─ all_subscriptions_terminated
  ├─ 无运行中的 worker
  ├─ 无 pending_tool_ids
  └─ 全部满足并经过宽限期
       └─ bridge.close_connection()
```

默认监控间隔为 `3s`，关闭宽限期为 `10s`。Cloud 连接异常时由桥接器重连；连接关闭后按心跳间隔继续向本地 downstream 发送心跳。

## 3. AgentLoop 公共方法交互流程

### 3.1 调用关系

| 公共方法 | 调用方 | 主要参与者 |
| --- | --- | --- |
| `start_sub(config, session_config=None)` | `proxy_sse_api.subscribe` | worker、bridge、close monitor |
| `on_send_messages(...)` | `proxy_message_api.submit_message` / `retry_message`、AgentLoop 自动回传 | worker、bridge、Cloud events.submit/retry |
| `on_process_tool(...)` | `tool_handler_api` 审批接口 | worker、ToolRunner、AgentLoop 内部任务 |
| `on_tool_miss(...)` | `proxy_message_api.retry_message` | worker、工具结果事件分发 |
| `stop_sub_event(sub_id, session_id)` | `proxy_sse_api.stop` | Cloud events.stop |
| `stop_sub(sub_id)` | `proxy_sse_api.subscribe` 的 `finally` | worker、bridge 订阅 |
| `stop_all()` | `app.py` 本地服务关闭 | worker、ToolRunner、bridge |
| `get_work_state(sub_id)` | 运行时状态查询 | worker state |

### 3.2 start_sub

```text
AgentLoop.start_sub(config, session_config=None)
  ├─ _stop_close_monitor()
  ├─ _terminated_since = None
  ├─ _ensure_close_monitor()
  ├─ 获取 _lock
  │    ├─ sub_id 已有运行中的 worker -> 返回其 state
  │    └─ 创建 _SubLoopWorker 并写入 _workers[sub_id]
  ├─ 按需通过 semaphore 获取并发许可
  └─ worker.start()
       ├─ bridge.subscribe(sub_id) 创建 upstream 队列
       └─ 启动消费协程 _run()
  └─ 返回 worker.state
```

只启动 worker 和订阅，不建立 Cloud SSE 连接。

### 3.3 on_send_messages

```text
AgentLoop.on_send_messages(
    loop_config, session_config, messages, retry_flag=False
) -> BaseResponse
  ├─ _get_sub_worker(loop_config, session_config)
  │    ├─ _stop_close_monitor()
  │    ├─ start_sub(config, session_config)
  │    ├─ bridge.ensure_connected(sub_id, headers, timeout)
  │    └─ worker.set_session_config(session_config)
  ├─ 构造 AddMessageRequest
  │    ├─ tenant_id / user_id / session_id / workspace_id
  │    ├─ parent_message_id
  │    ├─ llm 参数
  │    ├─ tools=session_config.tools
  │    └─ messages
  ├─ retry_flag=true -> cloud_client.events.retry(...)
  └─ retry_flag=false -> cloud_client.events.submit(...)
```

普通消息提交、重试和自动工具结果回传都通过此方法进入 Cloud。

### 3.4 on_process_tool

```text
AgentLoop.on_process_tool(
    session_id, tool_id, loop_config, session_config
)
  ├─ worker = _get_sub_worker(loop_config, session_config)
  │    └─ 确保 worker、Cloud SSE 连接、会话配置
  └─ asyncio.create_task(_run_approval_completed(...))
       ├─ runner.execute_by_id(session_id, tool_id, sub_id, user_token)
       └─ result 存在 -> _route_tool_completed(sub_id, result)
```

后台任务挂入 `worker._bg_tasks`，完成后自动移除；异常仅记录日志。

### 3.5 on_tool_miss

```text
AgentLoop.on_tool_miss(
    loop_config, session_config, tool_results
)
  ├─ worker = _get_sub_worker(loop_config, session_config)
  └─ 对每个 result
       └─ worker._on_publish_tool_result(result)
            ├─ 更新 worker.phase / pending_tool_ids
            └─ 推送工具状态到 downstream
```

用于重试时重新分发已有的工具结果；`proxy_message_api.retry_message` 随后调用 `on_send_messages(..., retry_flag=True)` 完成 Cloud 重试提交。

### 3.6 stop_sub_event

```text
AgentLoop.stop_sub_event(sub_id, session_id) -> BaseResponse | None
  ├─ _workers.get(sub_id)
  │    └─ 不存在 -> raise ValueError("work not start")
  └─ cloud_client.events.stop(
         session_id,
         headers=worker.config.headers,
     )
```

这是停止生成的控制请求，不销毁本地 worker；worker 仍在等待 Cloud 返回的 STOP 等 SSE 事件。

### 3.7 stop_sub

```text
AgentLoop.stop_sub(sub_id)
  ├─ 获取 _lock
  │    ├─ _workers.pop(sub_id)
  │    └─ 移除该 sub_id 的 _submitting_tool_batches 记录
  └─ worker.stop()
       ├─ 取消后台工具派发任务
       ├─ 取消 worker 主消费循环
       └─ bridge.unsubscribe(sub_id)
            ├─ 移除 upstream 订阅
            └─ 关闭该 sub_id 的 downstream 订阅
```

按 `sub_id` 精确清理，不影响其他订阅。

### 3.8 stop_all

```text
AgentLoop.stop_all()
  ├─ _stop_close_monitor()
  ├─ 获取 _lock
  │    ├─ 取出并清空 _workers
  │    └─ 清空 _submitting_tool_batches
  ├─ runner.cancel_all()
  ├─ await asyncio.gather(worker.stop())
  └─ bridge.close_connection()
```

用于本地服务退出，取消所有后台工具任务后停止全部 worker 并关闭 Cloud 连接。

### 3.9 get_work_state

```text
AgentLoop.get_work_state(sub_id)
  ├─ 找到 _workers[sub_id] -> 返回 worker.state
  └─ 未找到 -> 返回 None
```

仅读取当前内存中的 `SubLoopState`，不访问 Cloud 或数据库。
