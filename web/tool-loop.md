# Web 工具调用 Loop 时序

本文对应 Web 工具调用执行流程，描述从 SSE 工具调用、自动执行或人工审批、本地工具执行、结果保存到云端续跑的时序。

相关文件：

- `web/app/src/view/session/ChatPanel.tsx`：消费 SSE 消息，触发自动执行和人工审批。
- `web/app/src/runtime/session/tool-execution-loop.ts`：工具执行、结果查询与云端提交。
- `web/app/src/runtime/session/executor.ts`：保存工具调用和工具结果。
- `web/app/src/runtime/session/sse-message-util.ts`：父子消息合并、工具字段与 `executed` 标记。
- `web/app/src/view/session/StreamingMessage.tsx`：工具调用消息渲染。
- `web/ui/src/chat/ChatAssistantMessage.tsx`：工具执行块、审批按钮与执行结果展示。
- `local/src/loong_local/api/tool_handler_api.py`：本地工具审批执行接口。
- `local/src/loong_local/service/pending_tool_task_service.py`：待执行任务与执行结果存储。

## 时序图

```text
Cloud SSE          Executor             ChatPanel          Tool Loop          Local Gateway          Cloud
    │                  │                    │                   │                    │                  │
    │ tool_calling     │                    │                   │                    │                  │
    ├─────────────────>│                    │                   │                    │                  │
    │                  │ 保存工具调用消息    │                   │                    │                  │
    │                  ├───────────────────>│                   │                    │                  │
    │                  │                    │ 合并工具字段       │                    │                  │
    │                  │                    │ 读取工作区权限     │                    │                  │
    │                  │                    │                   │                    │                  │
    │                  │                    │ read / full       │                    │                  │
    │                  │                    ├──────────────────>│                    │                  │
    │                  │                    │                   │                    │                  │
    │                  │                    │ edit              │                    │                  │
    │                  │                    │ dangerous=true    │                    │                  │
    │                  │                    │ 显示审批按钮       │                    │                  │
    │                  │                    │<──────────────────┤                    │                  │
    │                  │                    │ 用户同意           │                    │                  │
    │                  │                    ├──────────────────>│                    │                  │
    │                  │                    │                   │                    │                  │
    │                  │                    │                   │ tools.approve      │                  │
    │                  │                    │                   ├───────────────────>│                  │
    │                  │                    │                   │                    │ 执行工具          │
    │                  │                    │                   │                    ├─────────────────>│
    │                  │                    │                   │                    │ 保存执行结果      │
    │                  │                    │                   │<───────────────────┤                  │
    │                  │                    │                   │                    │                  │
    │                  │                    │ onToolExecuted    │                    │                  │
    │                  │<───────────────────┼───────────────────┤                    │                  │
    │                  │ 更新父消息         │                   │                    │                  │
    │                  │ tool_call_messages │                   │                    │                  │
    │                  │ executed=true      │                   │                    │                  │
    │                  │                    │                   │                    │                  │
    │                  │                    │                   │ 查询执行结果        │                  │
    │                  │                    │                   ├───────────────────>│                  │
    │                  │                    │                   │<───────────────────┤                  │
    │                  │                    │                   │                    │                  │
    │                  │                    │                   │ 全部工具完成？      │                  │
    │                  │                    │                   │                    │                  │
    │                  │                    │                   │ 否 → 执行下一工具   │                  │
    │                  │                    │                   │                    │                  │
    │                  │                    │                   │ 是                 │                  │
    │                  │                    │                   │ events.submit      │                  │
    │                  │                    │                   ├──────────────────────────────────────>│
    │                  │                    │                   │                    │                  │
    │                  │                    │                   │                    │  继续下一轮 SSE   │
    │                  │                    │                   │<──────────────────────────────────────┤
    │                  │                    │                   │                    │                  │
```
