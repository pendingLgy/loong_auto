import {createEffect, createMemo, createSignal, For, onCleanup, onSettled, Show} from "solid-js";

import type {WorkspaceResponse} from "@loong/web-api";
import {ChatAssistantMessage, type ChatPermission, ChatUserMessage} from "@loong/ui";

import {useLocaleContext} from "../../context/LocaleContext";
import {useServerContext} from "../../context/ServerContext";
import {useSessionContext} from "../../context/SessionContext";
import {ComposePromptEdit} from "./ComposePromptEdit";
import {readSessionConfig} from "../../store/session-config";
import type {LocalChatMessage} from "../../runtime/session";
import {ThreeDotsLoadingIcon} from "../../assets/icons/ThreeDotsLoadingIcon";
import {createVirtualList} from "@solid-primitives/virtual";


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

  return <ChatAssistantMessage content={shown()} createdAt={props.createdAt} />;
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
  let scrollRef: HTMLDivElement | undefined;
  let scrollObserver: ResizeObserver | undefined;
  const [rootHeight, setRootHeight] = createSignal(0);

  const scrollToBottom = () => {
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        if (!scrollRef) return;
        scrollRef.scrollTo({
          top: scrollRef.scrollHeight,
          behavior: "auto",
        });
      });
    });
  };

  const observeScroll = (element: HTMLDivElement) => {
    scrollRef = element;
    scrollObserver?.disconnect();
    scrollObserver = new ResizeObserver(() => {
      setRootHeight(element.clientHeight);
      scrollToBottom();
    });
    scrollObserver.observe(element);
    setRootHeight(element.clientHeight);
  };

  onCleanup(() => scrollObserver?.disconnect());

  const permissionFromMode = (mode: string): ChatPermission =>
    mode === "full" ? "full" : mode === "workspace_write" ? "edit" : "read";

  const loadSelectedOption = async (sessionId: string) => {
    setConfigError(null);
    try {
      const storeSessionConfig = readSessionConfig(sessionId)

      const sessionConfigResponse = await serverApiClient().sessionConfig.get({sessionId});
      const workspaceResponse = await serverApiClient().workspace.get({id:sessionConfigResponse.workspace_id});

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

  const loadingHistoryList = async (sessionId: string) => {
    const messageResponse = await serverApiClient().message.list({
        session_id: sessionId,
        page: 1,
        page_size: 100,
      })

    // const rows = messageResponse.rows ?? [];
    // setMessages([...rows].sort((left, right) =>
    //       messageTime(left.created) - messageTime(right.created)));
  }

  const [dataReady,setDateReady] = createSignal(false)

  const [messages, setMessages] = createSignal<LocalChatMessage[]>(
    props.conversationId ? [...(sessionChatExecutor.messages(props.conversationId) ?? [])] : []
  );

  const rows = createMemo<LocalChatMessage[]>(() => {
    const list = messages();
    if (list[list.length - 1]?.role !== "user") return list;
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
    rootHeight,
    estimatedRowHeight: 120,
    overscanCount: 4,
  });

  const visibleIndexes = createMemo(() => {
    const state = virtual();
    return state.visibleItems.map((_, index) => state.firstIndex + index);
  });

  createEffect(
    () => rows().length,
    (count) => {
      if (count === 0) return;
      requestAnimationFrame(() => helpers.scrollToIndex(count - 1));
      scrollToBottom();
    },
  );

  // createEffect(
  //   () => virtual().containerHeight,
  //   () => scrollToBottom(),
  // );

  createEffect(
    () => props.conversationId?.trim() ?? "",
    (conversationId) => {
      if (!conversationId) {
        setMessages([]);
        return;
      }

      const syncMessages = () => {
        setMessages((sessionChatExecutor.messages(conversationId) ?? []).map((message) => ({...message})));
      };

      syncMessages();
      const unsubscribe = sessionChatExecutor.subscribe(conversationId,syncMessages);

      onCleanup(() => {
        unsubscribe();
      });
    }
  );

  onSettled(() => {
    if (!props.conversationId) {
      return;
    }
    setDateReady(false);
    void Promise.all([
      loadSelectedOption(props.conversationId),
      loadingHistoryList(props.conversationId),
    ])
      .then(() => {
        setDateReady(true);
      })
      .catch((error) => {
        console.error("Failed to load conversation data:", error);
      });
  })

  return (
    <div class="relative flex h-full min-h-0 flex-col">
      <div
        ref={observeScroll}
        onScroll={onScroll}
        class="min-h-0 flex-1 overflow-y-auto p-4 pb-48"
      >
        <Show
          when={dataReady()}
          fallback={(
            <div class="grid h-full place-items-center">
              <div class="grid max-w-md gap-1 text-center">
                <p class="m-0 text-sm font-medium text-slate-600 dark:text-slate-300">
                  {props.conversationId
                    ? t("chat.conversationTitle", "对话 {id}", {id: props.conversationId})
                    : t("chat.newConversation", "新对话")}
                </p>
                <p class="m-0 text-[12px] text-slate-400 dark:text-slate-500">
                  {loading()
                    ? t("common.loading", "加载中…")
                    : error() ?? t("chat.emptyDescription", "在下方输入提示词，开始与模型对话。")}
                </p>
              </div>
            </div>
          )}
        >
          <div class="mx-auto w-full max-w-3xl">
            <div
              style={{
                height: `${virtual().containerHeight}px`,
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
                <For each={visibleIndexes()}>
                  {(rowIndex) => {
                    const message = () => rows()[rowIndex];
                    return (
                      <div
                        ref={(element) => helpers.measureElement(element)}
                        data-index={rowIndex}
                        class="pb-5"
                      >
                        <Show when={message()}>
                          {(current) => (
                            <Show
                              when={current().role !== "loading"}
                              fallback={(
                                <div class="flex justify-start px-1 py-1">
                                  <div
                                    role="status"
                                    aria-label="正在生成"
                                    class="grid h-8 w-8 place-items-center text-indigo-500"
                                  >
                                    <ThreeDotsLoadingIcon class="h-6 w-6" />
                                  </div>
                                </div>
                              )}
                            >
                              <Show
                                when={current().role === "user"}
                                fallback={(
                                  <StreamingAssistantMessage
                                    content={current().content}
                                    createdAt={messageDate(current().created)}
                                    streaming={current().streaming}
                                  />
                                )}
                              >
                                <ChatUserMessage
                                  content={current().content}
                                  createdAt={messageDate(current().created)}
                                />
                              </Show>
                            </Show>
                          )}
                        </Show>
                      </div>
                    );
                  }}
                </For>
              </div>
            </div>
          </div>
        </Show>
      </div>

      <div class="pointer-events-none absolute inset-x-0 bottom-0 z-20 bg-gradient-to-t from-white via-white/95 to-transparent px-4 pb-4 pt-8 dark:from-slate-950 dark:via-slate-950/95">
        <div class="pointer-events-auto mx-auto w-full max-w-[calc(48rem+25px)] pr-[5px]">
          <div class="min-w-0 flex-1">
            <Show when={dataReady()}>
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
  );
}
