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
import {ChatAssistantMessage, type ChatPermission, ChatUserMessage} from "@loong/ui";

import {useLocaleContext} from "../../context/LocaleContext";
import {useServerContext} from "../../context/ServerContext";
import {useSessionContext} from "../../context/SessionContext";
import {ComposePromptEdit} from "./ComposePromptEdit";
import {readSessionConfig} from "../../store/session-config";
import type {LocalChatMessage} from "../../runtime/session";
import {createVirtualList} from "@solid-primitives/virtual";
import {ThreeDotsLoadingIcon} from "../../assets/icons/ThreeDotsLoadingIcon";
import {MessageStatus} from "../../runtime/session/types";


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
  session_id: message.session_id,
  model: message.model,
  created: message.created ? Math.floor(messageTime(message.created) / 1000) : null,
  role: message.role ?? "assistant",
  finish_reason: null,
  status: "stop",
  content: message.content ?? "",
  tool_calls: message.tool_calls ?? null,
  tool_call_id: message.tool_call_id ?? null,
  history: true,
  streaming: false,
});


interface StreamingAssistantMessageProps {
  content: string;
  createdAt: string;
  streaming: boolean;
}

/** 按 SSE 增量逐字显示助手消息。 */
/** 按 SSE 增量逐字显示助手消息。 */
function StreamingAssistantMessage(props: StreamingAssistantMessageProps) {
  // 流式开始时若为空则从 "" 开始追赶；已有内容时也从当前起点平滑推进
  const [shown, setShown] = createSignal(props.streaming ? "" : props.content);
  let timer: ReturnType<typeof setTimeout> | undefined;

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

      // 非流式状态（如历史消息或流已结束），直接完整展示
      if (!streaming) {
        if (current !== content) {
          setShown(content);
        }
        return;
      }

      // 目标文本变短（如重置或切换会话），直接对齐
      if (content.length < current.length) {
        setShown(content);
        return;
      }

      // 已经追上当前已收到的全部内容，等待下一条 SSE 增量
      if (current.length >= content.length) {
        return;
      }

      const step = () => {
        const latestContent = props.content;
        const latestCurrent = shown();

        if (!props.streaming) {
          setShown(latestContent);
          clearTimer();
          return;
        }

        if (latestContent.length < latestCurrent.length) {
          setShown(latestContent);
          clearTimer();
          return;
        }

        if (latestCurrent.length < latestContent.length) {
          // 积压较多时适当加快步长，防止流结束后尾巴拖太久
          const backlog = latestContent.length - latestCurrent.length;
          const delta = backlog > 40 ? Math.ceil(backlog / 10) : 1;
          setShown(latestContent.slice(0, latestCurrent.length + delta));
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

  return <ChatAssistantMessage content={shown()} createdAt={props.createdAt}/>;
}

export interface ChatPanelProps {
  conversationId: string;
}

/** 对话主面板；按动态路由中的对话 ID 加载消息。 */
export function ChatPanel(props: ChatPanelProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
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
  const [bottomScroll, setBottomScroll] = createSignal(false)
  const [messages, setMessages] = createSignal<LocalChatMessage[]>([]);

  const [pageNum, setPageNum] = createSignal(0);
  const [pageSize, setPageSize] = createSignal(10);
  const [hasMore, setHasMore] = createSignal(false);
  const [historyLoading, setHistoryLoading] = createSignal(false);
  const [sseMsgCount,setSseMsgCount] = createSignal(0)


  let settleBottomScrollTimer: number | undefined;
  let scrollRef: HTMLDivElement | undefined;
  // 首次进入页面时禁止滚动事件自动触发上拉分页，等用户主动滚动后再允许。
  let loadMoreAllowed = false;

  const permissionFromMode = (mode: string): ChatPermission =>
    mode === "full" ? "full" : mode === "workspace_write" ? "edit" : "read";

  const loadSelectedOption = async (sessionId: string) => {
    setConfigError(null);
    try {
      const storeSessionConfig = readSessionConfig(sessionId)

      const sessionConfigResponse = await serverApiClient().sessionConfig.get({sessionId});
      const workspaceResponse = await serverApiClient().workspace.get({id: sessionConfigResponse.workspace_id});

      setPermission(permissionFromMode(sessionConfigResponse.workspace_mode));
      setWorkspace(workspaceResponse);

      if (storeSessionConfig) {
        setProvider(storeSessionConfig.provider);
        setModel(storeSessionConfig.model);
        setThinkingLevel(storeSessionConfig.thinking_level)
      } else {
        // local db not save
        setProvider("");
        setThinkingLevel("")
      }

    } catch (reason) {
      setConfigError(reason instanceof Error ? reason.message : String(reason));
    }
  };

  const loadingHistoryList = async (sessionId: string, page = 1) => {
    if (historyLoading()) return;

    setHistoryLoading(true);
    const previousHeight = scrollRef?.scrollHeight ?? 0;
    const previousTop = scrollRef?.scrollTop ?? 0;

    try {
      const messageResponse = await serverApiClient().message.list({
        session_id: sessionId,
        page,
        page_size: pageSize(),
      });

      const serverMessages = [...(messageResponse.rows ?? [])]
        .sort((left, right) => messageTime(left.created) - messageTime(right.created))
        .map(fromServerMessage);

      const serverMessageIds = new Set<string>();

      for (const message of serverMessages) {
        if (message.message_id) serverMessageIds.add(message.message_id);
      }

      // 只按 message_id 比对，移除 SSE 存储中已由服务器持久化的重复消息。
      const localMessages = [...(sessionChatExecutor.messages(sessionId) ?? [])];
      const remainingLocal = localMessages.filter((message) =>
        !message.message_id || !serverMessageIds.has(message.message_id));
      sessionChatExecutor.replaceMessages(sessionId, remainingLocal);
      // 页面展示使用服务器消息替换同 message_id 的本地消息，保留尚未落库的消息。
      const display = new Map<string, LocalChatMessage>();
      messages().forEach((message, index) => {
        if (message.message_id && serverMessageIds.has(message.message_id)) return;
        const key = message.message_id
          ?? `local-${message.role}-${message.created}-${index}`;
        display.set(key, message);
      });
      for (const message of serverMessages) {
        const key = message.message_id
          ?? `server-${message.role}-${message.created}-${display.size}`;
        display.set(key, message);
      }

      const processed = [...display.values()].sort((left, right) =>
        messageTime(left.created) - messageTime(right.created));
      setMessages(processed.map((message) => ({...message})));

      const nextPageSize = messageResponse.page_size ?? pageSize();
      const nextTotal = messageResponse.total ?? 0;
      const nextHasMore = nextTotal > 0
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
    const list = messages();

    if (list[list.length - 1]?.role !== "user") {
      return [
        ...list,
        {
          id: "__empty__",
          session_id: props.conversationId,
          model: null,
          created: Math.floor(Date.now() / 1000),
          role: "empty",
          finish_reason: null,
          status: "running",
          content: "",
          tool_calls: null,
          tool_call_id: null,
          history: false,
          streaming: false,
        },
      ];
    }

    return [
      ...list,
      {
        id: "__loading__",
        session_id: props.conversationId,
        model: null,
        created: Math.floor(Date.now() / 1000),
        role: "loading",
        finish_reason: null,
        status: "running",
        content: "",
        tool_calls: null,
        tool_call_id: null,
        history: false,
        streaming: false,
      },
    ];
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
        status !== MessageStatus.STOP
      ) {
        continue;
      }

      const existingIdx = oldIndexById.get(inc.message_id);
      if (existingIdx !== undefined) {
        const existing = nextList[existingIdx];
        if (status !== MessageStatus.STOP) {
          nextList[existingIdx] = {
            ...existing,
            content: inc.content,
            status: inc.status,
          };
          hasChange = true;
        } else if (existing.content !== inc.content || existing.status !== inc.status) {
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
    }

    setMessages(nextList);
    setSseMsgCount((c) => c + 1);
  };

  const unsubscribe = sessionChatExecutor.subscribe(props.conversationId, syncMessages);


  /** 自动滚动到底部，使用定时器防抖 */
  const releasePin = () => {
    setBottomScroll(false);
    if (settleBottomScrollTimer !== undefined) {
      window.clearTimeout(settleBottomScrollTimer);
      settleBottomScrollTimer = undefined;
    }
  };

  const handleUserScroll = () => {
    loadMoreAllowed = true;
    releasePin();
  };

  const handlerScroll = (e: Event) => {
    if (
      loadMoreAllowed
      && scrollRef
      && hasMore()
      && !historyLoading()
      && scrollRef.scrollHeight > scrollRef.clientHeight
      && scrollRef.scrollTop <= 80
    ) {
      void loadingHistoryList(props.conversationId, pageNum() + 1);
    }

    if (bottomScroll()) {
      const lastIndex = virtual().lastIndex
      if (lastIndex) {
        helpers.scrollToIndex(lastIndex, scrollRef)
        const items = virtual().visibleItems
        const lastMsg = rows()[rows().length - 1]
        const end = items.filter(i => i.message_id === lastMsg.message_id)
        if (end && end.length > 0) {
          // 兜底：最多 500ms 后无论是否还在微调都释放，防止意外死锁
          if (settleBottomScrollTimer !== undefined) return;
          settleBottomScrollTimer = window.setTimeout(releasePin, 500);
        }
      }
    } else {
      onScroll(e);
    }
  };

  const scrollToBottom = () => {
    if (!scrollRef) return;
      scrollRef.scrollTop = virtual().containerHeight;
  };

  const bindScrollElement = (element: HTMLDivElement) => {
    scrollRef = element;
  };


  // 首次
  createEffect(
    () => ({
      len: rows().length,
      shouldScroll: loading(),
    }),
    (next) => {
      if (next.len > 0 && next.shouldScroll) {
        scrollToBottom();
      }
    }
  );

  // 打字机逐字增长导致虚拟列表总高度变化时，持续跟随到底部。
  createEffect(
    () => sseMsgCount(),
    () => {
      // TODO
    }
  );

  onSettled(() => {
    setLoading(false);
    void Promise.all([
      loadSelectedOption(props.conversationId),
      loadingHistoryList(props.conversationId, 1),
    ]).then(() => {
      setBottomScroll(true)
      setLoading(true);
    }).catch((error) => {
      console.error("Failed to load conversation data:", error);
    });
  })

  onCleanup(() => {
    loadMoreAllowed = false;
    unsubscribe();
  });

  return (
    <>
      <Show when={rows()}>
        <div
          class="h-full overflow-y-auto pt-4 scroll-smooth"
          onScroll={handlerScroll}
          ref={bindScrollElement}
          style={{
            "scroll-behavior": "smooth",
          }}
          onWheel={handleUserScroll}
          onPointerDown={handleUserScroll}
          onTouchStart={handleUserScroll}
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
              height: `${virtual().containerHeight + 180}px`,  //180 is prompt height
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
                  return (
                    <Switch>
                      <Match when={current().role === "user"}>
                        <div data-index={rowIndex()} ref={e => helpers.measureElement(e)}>
                          <ChatUserMessage
                            content={current().content}
                            createdAt={messageDate(current().created)}
                          />
                        </div>

                      </Match>
                      <Match when={current().role === "assistant"}>
                        <div data-index={rowIndex()} ref={e => helpers.measureElement(e)}>
                          <StreamingAssistantMessage
                            content={current().content}
                            createdAt={messageDate(current().created)}
                            streaming={current().streaming}
                          />
                        </div>
                      </Match>
                      <Match when={current().role === "empty"}>
                        <div data-index={rowIndex()} ref={e => helpers.measureElement(e)}></div>
                      </Match>
                      <Match when={current().role == "loading"}>
                        <div class="flex justify-start px-1 py-1" data-index={rowIndex()} ref={e => helpers.measureElement(e)}>
                          <div
                            role="status"
                            aria-label="正在生成"
                            class="grid h-8 w-8 place-items-center text-indigo-500"
                          >
                            <ThreeDotsLoadingIcon class="h-6 w-6"/>
                          </div>
                        </div>
                      </Match>
                    </Switch>
                  );
                }}
              </For>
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
