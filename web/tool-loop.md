# Web 工具调用 Loop 时序

本文描述 Web 端在当前工具调用架构中的职责与交互。工具持久化、工具执行、审批后的调度、工具结果回传以及云端续跑由 Local AgentLoop/ToolRunner 负责；Web 端负责工具状态展示和人工审批交互。

相关文件：

- `web/app/src/runtime/session/executor.ts`：消费 `tool_calling` 及三类工具状态事件并合并工具消息。
- `web/app/src/runtime/session/sse-message-util.ts`：工具字段转换与消息合并。
- `web/app/src/runtime/session/tool.ts`：提交工具审批决定。
- `web/app/src/view/session/ChatPanel.tsx`：消费消息并连接审批回调。
- `web/app/src/view/session/StreamingMessage.tsx`：渲染工具列表、当前运行工具与审批区域。
- `web/ui/src/chat/ChatToolApproval.tsx`：待审批工具的展示与批准/拒绝操作。
- `web/ui/src/chat/ChatToolList.tsx`：工具状态展示。
- `local/src/loong_local/loop/agent_loop.py`：Local AgentLoop 工具调度。
- `local/src/loong_local/loop/tool/tool_runner.py`：工具准入、审批分流与后台执行。
- `local/src/loong_local/api/tool_handler_api.py`：本地工具审批接口。
- `local/src/loong_local/service/pending_tool_task_service.py`：待处理工具任务与结果存储。

## 时序

```text
Cloud SSE          Executor            Web UI              Local AgentLoop        ToolRunner            Cloud
    │                  │                  │                       │                   │                  │
    │ tool_calling     │                  │                       │                   │                  │
    ├─────────────────>│                  │                       │                   │                  │
    │                  │ 合并工具调用消息 │                       │                   │                  │
    │                  ├─────────────────>│                       │                   │                  │
    │                  │                  │                       ├─ 持久化工具任务   │                  │
    │                  │                  │                       ├─ 准入检查 ────────>│                  │
    │                  │                  │                       │                   │                  │
    │                  │                  │                       │  非危险/已批准：   │                  │
    │                  │                  │                       │  TOOL_RUNNING     │                  │
    │                  │<─────────────────┼───────────────────────┤                   │                  │
    │                  │ 合并 running     │                       │                   │                  │
    │                  │                  │                       │                   ├─ 执行本地工具     │
    │                  │                  │                       │                   │                  │
    │                  │                  │                       │  危险且需审批：    │                  │
    │                  │<─────────────────┼───────────────────────┤  TOOL_WAITING_APPROVED                │
    │                  │ 合并 pending     │                       │                   │                  │
    │                  ├─────────────────>│                       │                   │                  │
    │                  │                  │ 显示审批按钮          │                   │                  │
    │                  │                  │ 用户同意/拒绝         │                   │                  │
    │                  │                  ├─ POST /api/tools/{session_id}/approved/{tool_id}            │
    │                  │                  │                       ├─ 更新审批状态     │                  │
    │                  │                  │                       ├─ on_process_tool  │                  │
    │                  │                  │                       ├──────────────────>│                  │
    │                  │                  │                       │                   ├─ 执行/跳过工具   │
    │                  │                  │                       │                   │                  │
    │                  │                  │                       │  TOOL_CALLED      │                  │
    │                  │<─────────────────┼───────────────────────┤<──────────────────┤                  │
    │                  │ 合并 success/failed、approval_status    │                   │                  │
    │                  │                  │                       │                   │                  │
    │                  │                  │                       │ 同一 parent_message_id 全部终态          │
    │                  │                  │                       ├─ 自动提交 tool 消息 ────────────────────>│
    │                  │                  │                       │                                       │
    │                  │                  │                       │                   │   Cloud 下一轮   │
    │                  │<────────────────── 新的 SSE 事件 ───────────────────────────────────────────────────┤
```

## Web 事件处理

`executor.handleEvent()` 对工具相关事件的处理：

```text
TOOL_CALLING
  -> appendToolCallingEvent(payload)
       ├── 保存 assistant 工具调用消息
       ├── 合并 tool_calls / remote_tool_calls
       └── 合并已有 tool_call_messages

TOOL_WAITING_APPROVED
TOOL_RUNNING
TOOL_CALLED
  -> appendToolCalledEvent(payload)
       ├── 查找 parent_message_id 对应的父消息
       ├── 合并工具结果子消息
       ├── 直接保存 run_status / approval_status
       └── 触发父消息工具数据刷新
```

工具状态直接读取返回消息字段：

```text
run_status       pending / running / success / failed
approval_status  pending / approved / rejected
```

## UI 状态判断

```text
StreamingMessage
  ├── currentTool：仅展示 run_status=running 的工具
  ├── ChatToolList：根据 run_status 展示 pending/running/success/failed
  └── ChatToolApproval：展示 approval_status=pending 且 run_status=pending 的工具

tool_waiting_approved  -> 等待审核
tool_running           -> 运行中
tool_called            -> 已完成 / 执行失败（由 run_status 区分）
```

## 审批

`web/app/src/runtime/session/tool.ts` 的 `tool_approval()` 仅调用：

```text
POST /api/tools/{session_id}/approved/{tool_id}
body: {approved, llm}
```

Local `tool_handler_api` 更新 `pending_tool_tasks` 后调用 `AgentLoop.on_process_tool()`，由 Local AgentLoop 继续执行并回传结果。Web 不再调用旧的工具轮询/续跑接口，也不负责提交工具结果。

## 结果回传与下一轮

```text
Local ToolRunner 后台完成
  -> AgentLoop._route_tool_completed()
  -> 查询同一 parent_message_id 下全部工具
  -> 全部为 success/failed 后
  -> Local AgentLoop.on_send_messages()
  -> Cloud events.submit()
  -> Cloud 开始下一轮模型调用
```

Web 只接收后续 SSE 事件（新的文本、thinking、工具调用或 stop/error），不承担自动续跑责任。
