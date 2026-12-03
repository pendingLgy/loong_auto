import {
  createEffect,
  createMemo,
  createSignal,
  For,
  Match,
  onCleanup,
  onSettled,
  Show,
  Switch
} from "solid-js";

import type {MessageResponse, WorkspaceResponse} from "@loong/web-api";
import {ChatAssistantMessage, type ChatPermission, type ChatTool, ChatUserMessage} from "@loong/ui";

import {useLocaleContext} from "../../context/LocaleContext";
import {useLoginContext} from "../../context/LoginContext";
import {useServerContext} from "../../context/ServerContext";
import {useSessionContext} from "../../context/SessionContext";
import {ComposePromptEdit} from "./ComposePromptEdit";
import {readSessionConfig} from "../../store/session-config";
import type {LocalChatMessage} from "../../runtime/session";
import {createToolExecutionLoop, mergeMessagesByParent} from "../../runtime/session";
import {createVirtualList} from "@solid-primitives/virtual";
import {ThreeDotsLoadingIcon} from "../../assets/icons/ThreeDotsLoadingIcon";
import {MessageRoles, MessageStatus} from "../../runtime/session/types";

const messageTime = (value: string | number | null) => {
  if (!value) return 0;
  const numeric = Number(value);
  if (!Number.isNaN(numeric)) {
    return numeric < 1_000_000_000_000 ? numeric * 1000 : numeric;
  }
  const time = Date.parse(String(value));
  return Number.isNaN(time) ? 0 : time;
};

const messageDate = (value: string | number | null) => {
  const time = messageTime(value);
  return time ? new Date(time).toISOString() : new Date().toISOString();
};

const fromServerMessage = (message: MessageResponse): LocalChatMessage => ({
  id: message.message_id ?? message.id,
  message_id: message.message_id ?? message.id,
  parent_message_id: message.parent_message_id ?? null,
  session_id: message.session_id,
  model: message.model,
  created: message.created ? Math.floor(messageTime(message.created) / 1000) : null,
  role: message.role ?? "assistant",
  finish_reason: message.finish_reason ?? null,
  status: message.status ?? "stop",
  content: message.content ?? "",
  tool_calls: message.tool_calls ?? null,
  tool_call_messages: message.tool_call_messages ?? null,
  remote_tool_calls: message.remote_tool_calls ?? null,
  tool_call_id: message.tool_call_id ?? null,
  history: true,
  streaming: false,
});


const measuredHeightCache = new Map<string, number>();

function MeasuredRow(props: {
  rowKey: string;
  index: number;
  measureElement: (el: HTMLElement) => void;
  children: any;
}) {
  let elRef: HTMLDivElement | undefined;

  return (
    <div
      data-index={props.index}
      style={{
        "min-height": measuredHeightCache.has(props.rowKey)
          ? `${measuredHeightCache.get(props.rowKey)}px`
          : undefined,
      }}
      ref={(el) => {
        elRef = el;
        props.measureElement(el);
        requestAnimationFrame(() => {
          if (elRef && elRef.offsetHeight > 0) {
            measuredHeightCache.set(props.rowKey, elRef.offsetHeight);
          }
        });
      }}
    >
      {props.children}
    </div>
  );
}

const shownLengthCache = new Map<string, number>();


const mergeRecordList = (
  current: Array<Record<string, unknown>> | null | undefined,
  incoming: Array<Record<string, unknown>> | null | undefined,
) => {
  if (!incoming?.length) return current ?? incoming;
  if (!current?.length) return incoming;

  const merged = new Map<string, Record<string, unknown>>();
  current.forEach((item, index) => {
    merged.set(String(item.id ?? item.tool_call_id ?? index), item);
  });
  incoming.forEach((item, index) => {
    const key = String(item.id ?? item.tool_call_id ?? index);
    const previous = merged.get(key);
    merged.set(key, previous ? {...previous, ...item} : item);
  });
  return [...merged.values()];
};

/** 合并增量 SSE 消息，保留并合并工具调用相关字段。 */
const mergeIncrementalMessage = (
  base: LocalChatMessage,
  incoming: LocalChatMessage,
): LocalChatMessage => ({
  ...base,
  ...incoming,
  content: incoming.content,
  status: incoming.status,
  tool_calls: mergeRecordList(base.tool_calls, incoming.tool_calls) ?? null,
  remote_tool_calls: mergeRecordList(
    base.remote_tool_calls,
    incoming.remote_tool_calls,
  ) as Array<Record<string, unknown>> | null,
  tool_call_messages: mergeRecordList(
    base.tool_call_messages,
    incoming.tool_call_messages,
  ) as Array<Record<string, unknown>> | null,
  tool_call_id: incoming.tool_call_id ?? base.tool_call_id,
});

/** 将 tool 子消息结果挂到 parent_message_id 对应消息的 tool_call_messages。 */
const collectParentToolResults = (list: LocalChatMessage[]) => {
  const nested = new Set<LocalChatMessage>();
  const byId = new Map<string, LocalChatMessage>();

  for (const message of list) {
    const id = message.message_id ?? message.id;
    if (id) byId.set(id, message);
  }

  for (const message of list) {
    if (message.role !== "tool" || !message.parent_message_id) continue;

    const parent = byId.get(message.parent_message_id);
    if (!parent) continue;

    const result = {
      id: message.id,
      role: "tool",
      status: message.status,
      content: message.content,
      tool_call_id: message.tool_call_id,
      created: message.created,
    };
    const results = [...(parent.tool_call_messages ?? [])];
    const index = results.findIndex((item) =>
      (message.id && String(item.id ?? "") === String(message.id))
      || (message.tool_call_id
        && String(item.tool_call_id ?? "") === String(message.tool_call_id)));

    if (index >= 0) results[index] = result;
    else results.push(result);
    parent.tool_call_messages = results;
    nested.add(message);
  }

  return nested;
};

interface StreamingAssistantMessageProps {
  messageKey: string;
  content: string;
  createdAt: string;
  streaming: boolean;
  status?: string;
  toolCalls?: Array<Record<string, unknown>> | null;
  onApproveTool?: (tool: ChatTool) => void | Promise<void>;
  onRejectTool?: (tool: ChatTool) => void | Promise<void>;
  onTick?: () => void;
}




const formatToolArguments = (value: unknown): string => {
  if (typeof value === "string") return value;
  if (value === undefined || value === null) return "";
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
};

const toChatTools = (
  toolCalls: Array<Record<string, unknown>> | null | undefined,
): ChatTool[] => (toolCalls ?? []).map((call, index) => {
  const fn = call.function as Record<string, unknown> | undefined;
  return {
    id: String(call.id ?? fn?.name ?? `tool-${index}`),
    name: String(call.name ?? fn?.name ?? "tool"),
    content: formatToolArguments(call.arguments ?? fn?.arguments),
    status: call.executed === true ? "approved" : undefined,
  };
});

/** 按 SSE 增量逐字显示助手消息。 */
function StreamingAssistantMessage(props: StreamingAssistantMessageProps) {

  const initialLength = props.streaming
    ? Math.min(shownLengthCache.get(props.messageKey) ?? 0, props.content.length)
    : props.content.length;

  const [shown, setShown] = createSignal(props.content.slice(0, initialLength));
  let timer: ReturnType<typeof setTimeout> | undefined;

  const updateShown = (nextText: string) => {
    setShown(nextText);
    if (props.streaming) {
      shownLengthCache.set(props.messageKey, nextText.length);
    } else {
      shownLengthCache.delete(props.messageKey);
    }
  };

  const clearTimer = () => {
    if (timer !== undefined) {
      clearTimeout(timer);
      timer = undefined;
    }
  };

  createEffect(
    () => [props.content, props.streaming] as const,
    ([content, streaming]) => {
      clearTimer();

      const current = shown();

      if (!streaming) {
        if (current !== content) {
          updateShown(content);
          props.onTick?.();
        }
        return;
      }

      if (content.length < current.length) {
        updateShown(content);
        props.onTick?.();
        return;
      }

      if (current.length >= content.length) {
        return;
      }

      const step = () => {
        const latestContent = props.content;
        const latestCurrent = shown();

        if (!props.streaming) {
          updateShown(latestContent);
          props.onTick?.();
          clearTimer();
          return;
        }

        if (latestContent.length < latestCurrent.length) {
          updateShown(latestContent);
          props.onTick?.();
          clearTimer();
          return;
        }

        if (latestCurrent.length < latestContent.length) {
          const backlog = latestContent.length - latestCurrent.length;
          const delta = backlog > 40 ? Math.ceil(backlog / 8) : backlog > 12 ? 2 : 1;
          updateShown(latestContent.slice(0, latestCurrent.length + delta));
          props.onTick?.();
          timer = setTimeout(step, 16);
        } else {
          clearTimer();
        }
      };

      timer = setTimeout(step, 16);
      onCleanup(clearTimer);
    },
  );

  onCleanup(clearTimer);

  return <ChatAssistantMessage content={shown()} createdAt={props.createdAt} />;
}

export interface ChatPanelProps {
  conversationId: string;
}

/** 对话主面板；按动态路由中的对话 ID 加载消息。 */
export function ChatPanel(props: ChatPanelProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
  const {loginUser} = useLoginContext();
  const {sessionChatExecutor} = useSessionContext();

  const [loading, setLoading] = createSignal(false);
  const [error, setError] = createSignal<string | null>(null);
  const [workspace, setWorkspace] = createSignal<WorkspaceResponse>({} as WorkspaceResponse);
  const [permission, setPermission] = createSignal<ChatPermission>("read");
  const [provider, setProvider] = createSignal("");
  const [model, setModel] = createSignal("");
  const [thinkingLevel, setThinkingLevel] = createSignal("");
  const [configError, setConfigError] = createSignal<string | null>(null);
  const [sessionId, setSessionId] = createSignal<string>(props.conversationId);
  const [followBottom, setFollowBottom] = createSignal(true);
  const [messages, setMessages] = createSignal<LocalChatMessage[]>([]);

  const [pageNum, setPageNum] = createSignal(0);
  const [pageSize, setPageSize] = createSignal(10);
  const [hasMore, setHasMore] = createSignal(false);
  const [historyLoading, setHistoryLoading] = createSignal(false);
  const [sseMsgCount, setSseMsgCount] = createSignal(0);
  const [waitingSse, setWaitingSse] = createSignal(false);

  let scrollRef: HTMLDivElement | undefined;
  let bottomRafId: number | undefined;
  let loadMoreAllowed = false;

  const permissionFromMode = (mode: string): ChatPermission =>
    mode === "full" ? "full" : mode === "workspace_write" ? "edit" : "read";

  const toolExecutionLoop = createToolExecutionLoop({
    client: () => serverApiClient(),
    sessionId: () => props.conversationId,
    identity: () => ({
      tenant_id: loginUser()?.tenant_id ?? "",
      user_id: loginUser()?.id ?? "",
    }),
    workspaceId: () => workspace().id,
    sessionTitle: () =>
      messages().find((message) => message.role === "user")
        ?.content.slice(0, 10) || "New chat",
    provider: () => provider(),
    model: () => model(),
  });

  const approveTool = async (
    message: LocalChatMessage,
    tool: ChatTool,
    approved: boolean,
  ) => {

    sessionChatExecutor.start()
    await toolExecutionLoop.resolve(message, tool.id, approved);
  };

  const loadSelectedOption = async (targetSessionId: string) => {
    setConfigError(null);
    try {
      const storeSessionConfig = readSessionConfig(targetSessionId);
      const sessionConfigResponse = await serverApiClient().sessionConfig.get({sessionId: targetSessionId});
      const workspaceResponse = await serverApiClient().workspace.get({id: sessionConfigResponse.workspace_id});

      setPermission(permissionFromMode(sessionConfigResponse.workspace_mode));
      setWorkspace(workspaceResponse);

      if (storeSessionConfig) {
        setProvider(storeSessionConfig.provider);
        setModel(storeSessionConfig.model);
        setThinkingLevel(storeSessionConfig.thinking_level);
      } else {
        setProvider("");
        setThinkingLevel("");
      }
    } catch (reason) {
      setConfigError(reason instanceof Error ? reason.message : String(reason));
    }
  };

  const scrollToBottomImmediate = () => {
    if (!scrollRef) return;
    scrollRef.scrollTop = Math.max(0, scrollRef.scrollHeight - scrollRef.clientHeight);
  };

  const scheduleFollowBottom = () => {
    if (!followBottom() || !scrollRef) return;
    if (bottomRafId !== undefined) return;
    bottomRafId = requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        bottomRafId = undefined;
        if (followBottom()) {
          scrollToBottomImmediate();
        }
      });
    });
  };

  const loadingHistoryList = async (targetSessionId: string, page = 1) => {
    if (historyLoading()) return;
    if (page == 1){
      sessionChatExecutor.remove_session(targetSessionId)
    }
    setHistoryLoading(true);
    const previousHeight = scrollRef?.scrollHeight ?? 0;
    const previousTop = scrollRef?.scrollTop ?? 0;

    try {
      const messageResponse = await serverApiClient().message.list({
        session_id: targetSessionId,
        page,
        page_size: pageSize(),
      });

      const serverMessagesRaw = [...(messageResponse.rows ?? [])]
        .sort((left, right) => messageTime(left.created) - messageTime(right.created))
        .map(fromServerMessage);

      const localMessagesRaw = [...(sessionChatExecutor.messages(targetSessionId) ?? [])];

      // 历史消息与本地 SSE 消息先统一去重，再一起做父子消息合并。
      const combined = new Map<string, LocalChatMessage>();
      localMessagesRaw.forEach((message, index) => {
        const key = message.message_id
          ?? message.id
          ?? `local-${message.role}-${message.created}-${index}`;
        combined.set(key, message);
      });
      serverMessagesRaw.forEach((message, index) => {
        const key = message.message_id
          ?? message.id
          ?? `server-${message.role}-${message.created}-${index}`;
        combined.set(key, message);
      });

      const mergedInput = [...combined.values(),...messages()];
      const nestedToolResults = collectParentToolResults(mergedInput);
      const processed = mergeMessagesByParent(
        mergedInput.filter((message) => !nestedToolResults.has(message)),
      ).sort((left, right) =>
        messageTime(left.created) - messageTime(right.created));

      setMessages(processed.map((message) => ({...message})));

      const nextPageSize = messageResponse.page_size ?? pageSize();
      const nextTotal = messageResponse.total ?? 0;
      const nextHasMore =
        nextTotal > 0
          ? page * nextPageSize < nextTotal
          : (messageResponse.rows?.length ?? 0) === nextPageSize;

      setPageNum(page);
      setPageSize(nextPageSize);
      setHasMore(nextHasMore);

      if (page > 1) {
        requestAnimationFrame(() => {
          requestAnimationFrame(() => {
            if (!scrollRef) return;
            const addedHeight = scrollRef.scrollHeight - previousHeight;
            scrollRef.scrollTop = previousTop + addedHeight;
          });
        });
      }
    } finally {
      setHistoryLoading(false);
    }
  };

  const rows = createMemo<LocalChatMessage[]>(() => {
    return messages()
  });

  const [virtual, onScroll, helpers] = createVirtualList({
    items: rows,
    rootHeight: 100,
    estimatedRowHeight: 24,
    overscanCount: 10,
  });

  const syncMessages = () => {
    const incomingMsgs = sessionChatExecutor.messages(props.conversationId) ?? [];
    if (incomingMsgs.length === 0) return;

    const old = messages();
    const oldIndexById = new Map<string | number, number>();
    for (let i = 0; i < old.length; i++) {
      const id = old[i].message_id;
      if (id != null) {
        oldIndexById.set(id, i);
      }
    }

    let hasChange = false;
    const nextList = [...old];
    const newMsgMap = new Map<string | number, LocalChatMessage>();

    for (let i = 0; i < incomingMsgs.length; i++) {
      const inc = incomingMsgs[i];
      if (inc.message_id == null) continue;

      const status = inc.status;
      if (
        status !== MessageStatus.START &&
        status !== MessageStatus.RUNNING &&
        status !== MessageStatus.STOP &&
        status !== MessageStatus.TOOL_CALLING
      ) {
        continue;
      }

      // maybe return null content
      if (
        (inc.content == null || inc.content == "") &&
        status != MessageStatus.STOP &&
        status !== MessageStatus.TOOL_CALLING
      ) {
        continue;
      }

      const existingIdx = oldIndexById.get(inc.message_id);

      if (existingIdx !== undefined) {
        const existing = nextList[existingIdx];
        if (existing.content !== inc.content) {
          nextList[existingIdx] = {
            ...existing,
            content: inc.content,
            status: inc.status,
          };
          hasChange = true;
        }
        continue;
      }

      const newMsg = newMsgMap.get(inc.message_id);
      if (newMsg) {
        newMsgMap.set(inc.message_id, {
          ...newMsg,
          content: inc.content,
          status: inc.status,
        });
      } else {
        newMsgMap.set(inc.message_id, {...inc});
      }
      hasChange = true;
    }

    if (!hasChange) return;

    if (newMsgMap.size > 0) {
      nextList.push(...newMsgMap.values());

      const last_msg = nextList[nextList.length - 1]
      if (last_msg.role != MessageRoles.USER) {
        setWaitingSse(false)
      } else {
        setWaitingSse(true)
      }

      // 发送新消息或收到新消息流时恢复底部跟随
      setFollowBottom(true);
    }

    const nestedToolResults = collectParentToolResults(nextList);
    const processed = mergeMessagesByParent(
        nextList.filter((message) => !nestedToolResults.has(message)),
      ).sort((left, right) =>
        messageTime(left.created) - messageTime(right.created));

    setMessages(processed);
    setSseMsgCount((c) => c + 1);
  };

  const unsubscribe = sessionChatExecutor.subscribe(props.conversationId, syncMessages);

  const handleUserScrollInterrupt = () => {
    loadMoreAllowed = true;
    if (!scrollRef) return;
    const distanceToBottom = scrollRef.scrollHeight - scrollRef.clientHeight - scrollRef.scrollTop;
    if (distanceToBottom > 16) {
      setFollowBottom(false);
    }
  };

  const handlerScroll = (e: Event) => {
    onScroll(e);
    if (!scrollRef) return;

    const distanceToBottom = scrollRef.scrollHeight - scrollRef.clientHeight - scrollRef.scrollTop;
    if (distanceToBottom <= 16) {
      setFollowBottom(true);
    }

    if (
      loadMoreAllowed &&
      hasMore() &&
      !historyLoading() &&
      scrollRef.scrollHeight > scrollRef.clientHeight &&
      scrollRef.scrollTop <= 80
    ) {
      void loadingHistoryList(props.conversationId, pageNum() + 1);
    }
  };

  const bindScrollElement = (element: HTMLDivElement) => {
    scrollRef = element;
  };

  createEffect(
    () => ({
      len: rows().length,
      ready: loading(),
      follow: followBottom(),
    }),
    (next) => {
      if (next.len > 0 && next.ready && next.follow) {
        scheduleFollowBottom();
      }
    }
  );

  createEffect(
    () => ({
      count: sseMsgCount(),
      follow: followBottom(),
    }),
    (next) => {
      if (next.count > 0 && next.follow) {
        scheduleFollowBottom();
      }
    }
  );

  onSettled(() => {
    setSessionId(props.conversationId);
    setLoading(false);
    setFollowBottom(true);
    void Promise.all([
      loadSelectedOption(props.conversationId),
      loadingHistoryList(props.conversationId, 1),
    ])
      .then(() => {
        setLoading(true);
        requestAnimationFrame(() => {
          scrollToBottomImmediate();
        });
      })
      .catch((err) => {
        console.error("Failed to load conversation data:", err);
      });
  });

  onCleanup(() => {
    loadMoreAllowed = false;
    if (bottomRafId !== undefined) {
      cancelAnimationFrame(bottomRafId);
      bottomRafId = undefined;
    }
    unsubscribe();
  });

  return (
    <>
      <Show when={rows()}>
        <div
          class="h-full overflow-y-auto pt-4"
          onScroll={handlerScroll}
          ref={bindScrollElement}
          onWheel={handleUserScrollInterrupt}
          onPointerDown={handleUserScrollInterrupt}
          onTouchStart={handleUserScrollInterrupt}
        >
          <Show when={historyLoading() && pageNum() > 0}>
            <div class="sticky top-0 z-20 flex justify-center py-2">
              <div
                role="status"
                aria-label="正在加载更多"
                class="grid h-8 w-12 place-items-center rounded-full bg-white/90 text-indigo-500 shadow-sm dark:bg-slate-900/90"
              >
                <ThreeDotsLoadingIcon class="h-6 w-6" />
              </div>
            </div>
          </Show>

          <div
            class="mx-auto w-full max-w-3xl"
            style={{
              height: `${virtual().containerHeight + 220}px`,
              position: "relative",
            }}
          >
            <div
              style={{
                position: "absolute",
                top: `${virtual().viewerTop}px`,
                left: 0,
                width: "100%",
              }}
            >
              <For each={virtual().visibleItems} keyed={false}>
                {(current, index) => {
                  const rowIndex = () => virtual().firstIndex + index;
                  const rowKey = () => String(current().message_id ?? current().id ?? rowIndex());

                  return (
                    <MeasuredRow
                      rowKey={rowKey()}
                      index={rowIndex()}
                      measureElement={helpers.measureElement}
                    >
                      <Switch>
                        <Match when={current().role === "user"}>
                          <ChatUserMessage
                            content={current().content}
                            createdAt={messageDate(current().created)}
                          />
                        </Match>
                        <Match when={current().role === "assistant"}>
                          <Show
                            when={current().tool_calls}
                            fallback={(
                              <StreamingAssistantMessage
                                messageKey={rowKey()}
                                content={current().content}
                                createdAt={messageDate(current().created)}
                                streaming={false}
                              />
                            )}
                          >
                            {(() => {
                              const tools = toChatTools(current().tool_calls);
                              return (
                                <ChatAssistantMessage
                                  content={current().content}
                                  createdAt={messageDate(current().created)}
                                  currentTool={tools.map((tool) => tool.name).join("、")}
                                  tools={tools}
                                  onApproveTool={(tool) => approveTool(current(), tool, true)}
                                  onRejectTool={(tool) => approveTool(current(), tool, false)}
                                />
                              );
                            })()}
                          </Show>
                        </Match>
                      </Switch>
                    </MeasuredRow>
                  );
                }}
              </For>
              <Show when={waitingSse()}>
                <div
                  class="flex justify-start px-1 py-1"
                >
                  <div
                    role="status"
                    aria-label="正在生成"
                    class="grid h-8 w-8 place-items-center text-indigo-500"
                  >
                    <ThreeDotsLoadingIcon class="h-6 w-6"/>
                  </div>
                </div>
              </Show>
            </div>
          </div>
        </div>

        <div class="relative flex">
          <div
            class="pointer-events-none absolute inset-x-0 bottom-0 z-20 bg-gradient-to-t from-white via-white/95 to-transparent px-4 pb-4 pt-8 dark:from-slate-950 dark:via-slate-950/95">
            <div class="pointer-events-auto mx-auto w-full max-w-[calc(48rem+25px)] pr-[5px]">
              <div class="min-w-0 flex-1">
                <Show when={loading()}>
                  <ComposePromptEdit
                    conversationId={sessionId()}
                    selectedWorkspace={workspace()}
                    selectedPermission={permission()}
                    selectedProvider={provider()}
                    selectedModel={model()}
                    selectedThinkingLevel={thinkingLevel()}
                  />
                </Show>
              </div>
            </div>
          </div>
        </div>
      </Show>
    </>
  );
}
