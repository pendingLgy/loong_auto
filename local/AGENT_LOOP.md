# Local AgentLoop 架构

AgentLoop 位于本地网关 `local/src/loong_local/loop`，负责把一条 Cloud SSE 连接上的对话事件按 `sub_id` 分发到 Web，并协调本地工具任务的持久化、审批、执行和结果回传。

## 1. 架构

```text
                        ┌──────────────────────────────┐
                        │        Cloud Service         │
                        │   LLM / SSE / 消息持久化      │
                        └───────────────┬──────────────┘
                                        │
                        一条 client_id SSE 连接
                                        │
                        ┌───────────────▼──────────────┐
                        │      CloudSSEBridge          │
                        │  上下游订阅 / 事件分流         │
                        │  重连 / 心跳 / 终止状态        │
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
```

### 核心组件

| 组件 | 文件 | 职责 |
| --- | --- | --- |
| `CloudSSEBridge` | `loop/brige/cloud_sse_bridge.py` | 维护单条 Cloud SSE 连接，管理各 `sub_id` 的上下游订阅，处理重连、心跳、事件分流和终止状态 |
| `SSESubscription` | `loop/brige/sse_event.py` | 每个上游/下游订阅的异步事件队列，提供消费、排空和关闭 |
| `_SubLoopWorker` | `loop/agent_loop.py` | 每个 `sub_id` 的消费循环，处理 `TOOL_CALLING`、持久化工具任务、派发执行、推送下游事件和心跳 |
| `ToolRunner` | `loop/tool/tool_runner.py` | 工具准入、危险审批分流、后台执行去重、状态回写和完成回调 |
| `AgentLoop` | `loop/agent_loop.py` | 管理 worker 池、worker 生命周期、审批恢复、工具结果批量回传 Cloud 和连接关闭监控 |
| `ToolExecutor` | `tools/tool_executor.py` | 执行已准入工具，负责本地安全策略和工具实际执行 |
| `PendingToolTaskService` | `service/pending_tool_task_service.py` | 持久化 `pending_tool_tasks` 及查询工具结果 |

### 标识关系

```text
client_id           Local 网关连接 Cloud 的 SSE 连接标识
sub_id              Web/用户连接标识，当前使用 user_token
session_id          会话标识
parent_message_id   工具调用所属 assistant 消息 ID
tool_id             工具调用 ID
```

一个 Local 网关只维护一条 Cloud SSE 连接；事件通过 `LoopEvent.sub_id` 路由到对应 worker 和下游 Web 订阅。`connected` / `heartbeat` 不带 `sub_id`，会广播给所有订阅。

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
  ├─ agent_loop.start_sub(SubLoopConfig(
  │      sub_id=user_token,
  │      user_token=user_token,
  │      headers=...,
  │      pause_on_approval=True
  │  ))
  ├─ downstream = bridge.subscribe_downstream(user_token)
  ├─ 返回 connected SSE 事件
  └─ 持续读取 downstream 队列并推送给浏览器
```

Web 断开 SSE 后，`proxy_sse_api` 在 `finally` 中调用 `agent_loop.stop_sub(sub_id)` 回收 worker 和订阅。

这一步只启动本地 worker/订阅，不建立 Cloud SSE 连接。

### 2.2 提交消息

```text
Web
  │ POST /api/cloud/session/{session_id}/message
  ▼
proxy_message_api.submit_message
  ├─ 读取供应商配置
  ├─ 组装工具定义和模型配置
  ├─ agent_loop.submit(loop_config, model_config)
  │    ├─ start_sub / 复用 worker
  │    ├─ worker.set_model_config(model_config)
  │    └─ bridge.ensure_connected(sub_id, headers)
  └─ cloud_client.events.submit(sub_id, session_id, body, headers)
```

Cloud SSE 连接只在提交消息时按需建立。建立失败或超时，提交接口返回“SSE连接失败”。

### 2.3 接收 TOOL_CALLING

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

工具任务先持久化再派发，避免审批请求在任务写入数据库前查询失败。

### 2.4 工具准入、审批与执行

```text
ToolRunner.execute_by_id(session_id, tool_id, sub_id, user_token)
  ├─ 读取 pending_tool_tasks
  │    ├─ 不存在 -> 返回 None
  │    ├─ success/failed -> 返回终态快照
  │    └─ rejected -> 返回拒绝快照
  │
  ├─ 加载 session config
  ├─ ToolExecutor.inspect()
  │
  ├─ 危险操作且非全托管且未批准
  │    ├─ 更新 pending/pending
  │    └─ 返回 TOOL_WAITING_APPROVED 所需快照
  │
  └─ 允许执行
       ├─ 更新 approved/running
       ├─ 返回 TOOL_RUNNING 所需快照
       └─ 后台 submit() 执行工具
```

工具状态通过三类事件推送 downstream：

```text
TOOL_WAITING_APPROVED -> approval_status=pending, run_status=pending
TOOL_RUNNING          -> approval_status=approved, run_status=running
TOOL_CALLED           -> run_status=success/failed
```

事件由 `_SubLoopWorker.on_execution_result()` 构造并通过：

```python
bridge.publish_downstream(sub_id, event)
```

推送给对应 Web 订阅。

### 2.5 人工审批

```text
Web 收到 TOOL_WAITING_APPROVED
  │
  ▼
POST /api/tools/{session_id}/approved/{tool_id}
  ├─ 更新 pending_tool_tasks 的 approval_status / run_status
  └─ agent_loop.on_tool_approval_completed(
         session_id, tool_id, loop_config, model_config
     )
         │
         ▼
    后台 _run_approval_completed()
      ├─ ToolRunner.execute_by_id(...)
      └─ _route_tool_completed(sub_id, result)
```

审批接口传入 `SubLoopConfig` 和 `SubLoopModelConfig`，保证审批完成后的执行能够继续使用原会话配置并回传工具结果。

### 2.6 工具结果自动回传 Cloud

ToolRunner 后台任务完成时触发：

```text
ToolRunner on_completed(sub_id, result)
  │
  ▼
AgentLoop._route_tool_completed(sub_id, result)
  ├─ _try_send_tool_done_message(result, session_id, worker)
  │    ├─ 查询同一 parent_message_id 下全部 pending_tool_tasks
  │    ├─ 只有全部进入终态后才继续
  │    ├─ 构造 tool 消息（status=TOOL_CALLED）
  │    ├─ 按 (sub_id, parent_message_id) 批次去重
  │    └─ cloud_client.events.submit(
  │           sub_id=sub_id,
  │           session_id=session_id,
  │           body=AddMessageRequest,
  │           headers=headers,
  │       )
  └─ worker.on_execution_result(result)
       └─ 推送 TOOL_CALLED 到 downstream
```

Web 端只消费 SSE 工具状态；工具结果回传和 Cloud 续跑由 Local AgentLoop 自动完成。

### 2.7 回合结束与连接关闭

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

默认监控间隔为 `3s`，关闭宽限期为 `10s`。Cloud 连接异常时，桥接器负责重连；连接关闭后按心跳间隔继续向本地 downstream 发送心跳。

## 3. 关键协作关系

```text
proxy_sse_api       -> AgentLoop.start_sub        -> Worker / downstream SSE
proxy_message_api   -> AgentLoop.submit           -> Cloud SSE 按需建连 + Cloud 提交
ToolHandler API     -> AgentLoop.on_tool_approval_completed -> ToolRunner 恢复执行
Worker              -> ToolRunner.execute_by_id   -> 本地工具执行
ToolRunner callback -> AgentLoop._route_tool_completed -> 自动提交 Cloud + 推送下游事件
Bridge              -> AgentLoop._monitor_bridge_close -> 满足条件后关闭 Cloud SSE
```

## 4. AgentLoop 公共方法交互流程

### 4.1 方法调用关系

| 公共方法 | 调用方 | 主要参与者 |
| --- | --- | --- |
| `start_sub(config, model_config=None)` | `proxy_sse_api.subscribe` | worker、bridge、close monitor |
| `submit(config, model_config)` | `proxy_message_api.submit_message` / `retry_message`、`on_tool_approval_completed`、`on_tool_miss` | worker、bridge、Cloud SSE |
| `stop_sub(sub_id)` | `proxy_sse_api` SSE 断开后的 `finally` | worker、bridge 订阅 |
| `stop_all()` | `app.py` 本地服务关闭生命周期 | worker、ToolRunner、bridge |
| `get_state(sub_id)` | 运行时状态查询 | worker state |
| `on_tool_approval_completed(...)` | `tool_handler_api` 审批接口 | worker、ToolRunner、AgentLoop 内部任务 |
| `on_tool_miss(...)` | `proxy_message_api.retry_message` | worker、ToolRunner 结果分发 |

### 4.2 start_sub

```text
proxy_sse_api.subscribe
  │
  ▼
AgentLoop.start_sub(config, model_config=None)
  ├─ _stop_close_monitor()              # 暂停可能触发的自动关连
  ├─ _terminated_since = None
  ├─ _ensure_close_monitor()            # 确保后台关闭监控任务存在
  ├─ 获取 _lock
  │    ├─ sub_id 已有运行中的 worker -> 返回其 state
  │    └─ 创建 _SubLoopWorker 并写入 _workers[sub_id]
  ├─ 如有并发信号量，获取许可后执行 worker.start()
  │    └─ worker.start()
  │         ├─ bridge.subscribe(sub_id)  # 创建 upstream 队列
  │         └─ 启动 worker 消费任务 _run()
  └─ 返回 worker.state
```

交互说明：

- `start_sub` 只启动 worker 和订阅队列，不调用 `bridge.ensure_connected()`；
- 如果同一 `sub_id` 的 worker 已经在运行，返回当前状态；
- `start_sub` 会先取消关闭监控，避免新会话启动过程中 Cloud 连接被关闭。

### 4.3 submit

```text
proxy_message_api.submit_message / retry_message
  │
  ▼
AgentLoop.submit(config, model_config)
  ├─ _stop_close_monitor()
  ├─ _terminated_since = None
  ├─ state = await start_sub(config)
  ├─ worker = _workers.get(config.sub_id)
  ├─ await bridge.ensure_connected(
  │      sub_id=config.sub_id,
  │      headers=config.headers,
  │      timeout=config.connect_timeout,
  │  )
  ├─ worker.set_model_config(model_config)
  └─ 返回 state
```

交互说明：

- `submit` 负责把“本地 worker 已运行”和“Cloud SSE 已连接”组合起来；
- `ensure_connected` 会创建或复用该 `sub_id` 的 upstream 订阅，并建立底层 Cloud SSE 连接；
- `model_config` 在连接成功后写入 worker，供后续工具结果自动提交 Cloud 使用；
- 校验失败时 `ensure_connected` 抛出 `CloudSSEConnectionError`，由调用接口转换为 SSE 连接失败响应。

### 4.4 stop_sub

```text
proxy_sse_api.subscribe 的 finally
  │
  ▼
AgentLoop.stop_sub(sub_id)
  ├─ 获取 _lock
  │    ├─ _workers.pop(sub_id)
  │    └─ 删除该 sub_id 对应的 _submitting_tool_batches 记录
  └─ await worker.stop()
       ├─ 取消 worker 的后台工具派发任务
       ├─ 取消 worker 的主消费循环
       └─ bridge.unsubscribe(sub_id)
            ├─ 从 bridge 移除 upstream 订阅
            └─ 关闭该 sub_id 的 downstream 订阅
```

交互说明：

- 同一个 `sub_id` 的 Web SSE 连接关闭后调用；
- 清理范围限定在该 `sub_id`，不影响其他 `sub_id` 的 worker 和订阅；
- worker 停止时也会清理正在执行的工具派发任务。

### 4.5 stop_all

```text
app.py 本地服务关闭
  │
  ▼
AgentLoop.stop_all()
  ├─ _stop_close_monitor()
  ├─ 获取 _lock
  │    ├─ 取出并清空 _workers
  │    └─ 清空 _submitting_tool_batches
  ├─ _terminated_since = None
  ├─ runner.cancel_all()                 # 取消所有后台工具任务
  ├─ await asyncio.gather(worker.stop()) # 并发停止全部 worker
  └─ bridge.close_connection()           # 关闭 Cloud SSE 底层连接
```

交互说明：

- 用于本地服务退出，不是单个 Web 连接断开；
- 先取消工具任务，再停止 worker，最后关闭 Cloud 连接；
- `stop_all()` 不负责删除数据库中的历史工具任务。

### 4.6 get_state

```text
get_state(sub_id)
  ├─ 找到 _workers[sub_id]
  │    └─ 返回 worker.state
  └─ 未找到
       └─ 返回 None
```

返回的 `SubLoopState` 当前包含：

```text
client_id
sub_id
session_id
phase
pending_tool_ids
last_event
error
```

该方法只读取当前内存中的 worker 状态，不访问 Cloud 或数据库。

### 4.7 on_tool_approval_completed

```text
tool_handler_api 审批接口
  │（approved / rejected 都会调用）
  ▼
AgentLoop.on_tool_approval_completed(
    session_id, tool_id, loop_config, model_config
)
  ├─ await submit(loop_config, model_config)
  ├─ worker = _workers.get(loop_config.sub_id)
  ├─ 创建后台任务 _run_approval_completed(...)
  └─ 把任务挂入 worker._bg_tasks
       │
       ▼
  _run_approval_completed()
    ├─ runner.execute_by_id(session_id, tool_id, sub_id, user_token)
    └─ result 存在
         └─ await _route_tool_completed(sub_id, result)
              ├─ _try_send_tool_done_message(...)
              │    └─ 全部工具终态后自动提交 Cloud
              └─ worker.on_execution_result(result)
                   └─ publish_downstream(TOOL_CALLED)
```

交互说明：

- 审批调用不会阻塞在工具实际执行上，接口返回后由后台任务继续；
- 后台任务取消时会重新抛出 `CancelledError`；
- 异常会记录日志，不向审批接口抛出未处理异常；
- 后台任务完成后从 `worker._bg_tasks` 移除。

### 4.8 on_tool_miss

```text
proxy_message_api.retry_message
  │
  ▼
AgentLoop.on_tool_miss(
    loop_config, model_config, tool_results
)
  ├─ await submit(loop_config, model_config)
  ├─ worker = _workers.get(loop_config.sub_id)
  └─ 对每个 tool_result
       └─ await worker.on_execution_result(result)
            ├─ 更新 worker.phase / pending_tool_ids
            └─ 生成对应工具状态事件并推送 downstream
```

交互说明：

- 用于重试场景下，将未处于运行态的既有工具结果重新合并到 Loop 状态和下游 SSE；
- `on_tool_miss` 本身不调用 `runner.execute_by_id()`，也不负责 `retry_message` 的 Cloud 重试提交；
- `proxy_message_api.retry_message` 在调用 `on_tool_miss` 后自行构造并提交 Cloud `events.retry(...)` 请求。
