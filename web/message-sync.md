# ChatPanel 消息加载与增量同步

本文对应 `web/app/src/view/session/ChatPanel.tsx`，描述历史消息加载与增量消息同步的流程。

## 历史消息加载

```text
loadingHistoryList(targetSessionId, page)
  │
  │ 作用：加载历史消息或继续向上翻页
  ▼
historyLoading()
  │
  ├── true
  │     └── 返回
  │           作用：避免重复请求和分页错乱
  │
  └── false
        │
        ▼
page === 1
  │
  ├── 是
  │     └── sessionChatExecutor.remove_session(targetSessionId)
  │           作用：清理该会话的本地持久化消息
  │
  └── 否
        │
        ▼
setHistoryLoading(true)
记录 previousHeight / previousTop
  │
  │ 作用：为翻页后恢复视口位置提供基准
  ▼
message.list({ session_id, page, page_size })
  │
  │ 作用：获取服务器历史消息
  ▼
rows.map(fromServerMessage)
  │
  │ 作用：转换为本地消息结构
  ▼
sessionChatExecutor.messages(targetSessionId)
  │
  │ 作用：读取本地 SSE 消息和工具结果
  ▼
合并 messages() + serverMessages + localMessages
  │
  │ 作用：避免刷新时丢失已显示内容
  ▼
assembleMessagesByParent([...])
  │
  ├── 合并 tool 子消息
  ├── 合并 assistant 子消息
  ├── 标记 executed
  └── 过滤已消费子消息
       作用：恢复父子工具关系，生成可渲染列表
  │
  ▼
messageTime(created) 升序排序
  │
  │ 作用：保证消息时间顺序稳定
  ▼
setMessages(processed)
  │
  │ 作用：触发聊天列表重新渲染
  ▼
计算 nextPageSize / nextTotal / nextHasMore
  │
  │ 作用：决定是否还能继续加载
  ▼
setPageNum / setPageSize / setHasMore
  │
  │ 作用：更新分页状态
  ▼
page > 1
  │
  └── scrollTop = previousTop + (新高度 - previousHeight)
        作用：上方插入历史后保持当前阅读位置
  │
  ▼
finally setHistoryLoading(false)
  │
  │ 作用：释放加载状态，允许后续请求
```

## 增量消息同步

```text
syncMessages()
  │
  │ 作用：消费执行器最新消息并增量刷新聊天列表
  ▼
sessionChatExecutor.messages(conversationId)
  │
  │ 作用：读取最新本地消息快照
  ▼
incoming 为空
  │
  └── 返回
        作用：无数据时跳过刷新
  │
  ▼
messages() + oldIndexById
  │
  │ 作用：记录当前显示消息及其位置
  ▼
遍历 incoming
  │
  ├── message_id 为空
  │     └── 跳过
  │           作用：无法去重的消息不进入列表
  │
  ├── status 不在 START / RUNNING / STOP / TOOL_CALLING
  │     └── 跳过
  │           作用：过滤 connected、heartbeat 等非消息状态
  │
  ├── content 为空且不是 STOP / TOOL_CALLING
  │     └── 跳过
  │           作用：过滤空增量块
  │
  ├── old 中已有同 message_id
  │     └── mergeIncrementalMessage(existing, incoming)
  │           作用：合并内容并保留 tool_calls、
  │                 remote_tool_calls、tool_call_messages
  │
  └── old 中没有
        ├── newMsgMap 中已有同 message_id
        │     └── mergeIncrementalMessage
        │           作用：同一批内重复消息只保留一条
        │
        └── 首次出现
              └── newMsgMap.set
                    作用：收集待追加的新消息
  │
  ▼
hasChange === false
  │
  ├── setWaitingSse(false)
  └── 返回
        作用：结束等待状态，避免无意义刷新
  │
  ▼
newMsgMap.size > 0
  ├── nextList.push(...newMsgMap)
  │     作用：把新消息追加到列表末尾
  ├── 根据最后一条角色更新 waitingSse
  │     作用：控制等待回复提示
  └── setFollowBottom(true)
        作用：新消息到达时恢复底部跟随
  │
  ▼
permissionReady()
  │
  └── 扫描 nextList
        条件：
          role === assistant
          status === tool_calling
          finish_reason === "tool_calls"
          streaming === false
          tool_calls 非空
        │
        └── toolExecutionLoop.autoExecute(message, permission())
              作用：消息流结束后自动执行工具
  │
  ▼
assembleMessagesByParent(nextList)
  │
  │ 作用：合并父子工具消息，标记 executed
  ▼
按 messageTime(created) 升序排序
  │
  │ 作用：保持消息时间顺序
  ▼
setMessages(processed)
  │
  │ 作用：刷新聊天界面
  ▼
setSseMsgCount(count + 1)
  │
  │ 作用：通知依赖 SSE 计数的视图更新
```
