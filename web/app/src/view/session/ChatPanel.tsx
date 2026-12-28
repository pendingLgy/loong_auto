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

import {MessageResponse, MessageRoles, MessageStatus, WorkspaceResponse} from "@loong/web-api";
import {type ChatPermission, type ChatTool, ChatUserMessage, MessageTips} from "@loong/ui";

import {useLayoutContext} from "../../context/LayoutContext";
import {useServerContext} from "../../context/ServerContext";
import {ComposePromptEdit} from "./ComposePromptEdit";
import {readSessionConfig} from "../../store/session-config";
import {LocalChatMessage} from "../../runtime/session";
import {
  createToolExecutionLoop,
  messageTime,
  messageDate,
  fromServerMessage,
  mergeIncrementalMessage
} from "../../runtime/session";
import {createVirtualList} from "@solid-primitives/virtual";
import {ThreeDotsLoadingIcon} from "../../assets/icons/ThreeDotsLoadingIcon";
import {StreamingAssistantMessage} from "./StreamingMessage";
import {emitOpenFile} from "../../event-bus";
import {useLoginContext} from "../../context/LoginContext";
import {useChatContext} from "../../context/ChatContext";
import {toErrorMessage} from "../../runtime/http/http-client";

const measuredHeightCache = new Map<string, number>();

function MeasuredRow(props: {
  rowKey: string;
  index: number;
  measureElement: (el: HTMLElement) => void;
  onRegisterRemeasure?: (rowKey: string, fn: () => void) => void;
  children: any;
}) {
  let elRef: HTMLDivElement | undefined;
  let observer: ResizeObserver | undefined;
  let lastHeight = 0;

  const measureNow = (invalidateCache: boolean) => {
    if (invalidateCache) {
      measuredHeightCache.delete(props.rowKey);
    }
    if (!elRef) return;

    // 折叠/重测前先解除 min-height 锁定，允许高度收缩
    if (invalidateCache) {
      elRef.style.minHeight = "";
    }

    props.measureElement(elRef);

    requestAnimationFrame(() => {
      if (!elRef) return;
      const h = elRef.offsetHeight;
      if (h > 0) {
        lastHeight = h;
        measuredHeightCache.set(props.rowKey, h);
        elRef.style.minHeight = `${h}px`;
      }
    });
  };

  props.onRegisterRemeasure?.(props.rowKey, () => {
    measureNow(true);
    // 再补一帧，防止内部折叠/展开布局滞后
    requestAnimationFrame(() => {
      if (!elRef) return;
      elRef.style.minHeight = "";
      props.measureElement(elRef);
      const h = elRef.offsetHeight;
      if (h > 0 && h !== lastHeight) {
        lastHeight = h;
        measuredHeightCache.set(props.rowKey, h);
        elRef.style.minHeight = `${h}px`;
      }
    });
  });

  onCleanup(() => {
    observer?.disconnect();
    observer = undefined;
  });

  return (
    <div
      data-index={props.index}
      ref={(el) => {
        elRef = el;
        observer?.disconnect();
        observer = new ResizeObserver((entries) => {
          const entry = entries[0];
          if (!entry || !elRef) return;
          const nextHeight = Math.round(entry.contentRect.height);
          if (nextHeight > 0 && nextHeight !== lastHeight) {
            lastHeight = nextHeight;
            measuredHeightCache.set(props.rowKey, nextHeight);
            props.measureElement(elRef);
          }
        });
        observer.observe(el);
        measureNow(false);
      }}
    >
      {props.children}
    </div>
  );
}

export interface ChatPanelProps {
  conversationId: string;
}

/** 对话主面板；按动态路由中的对话 ID 加载消息。 */
export function ChatPanel(props: ChatPanelProps) {
  const {serverApiClient} = useServerContext();
  const {sessionChatExecutor} = useChatContext();
  const {setRightOpenFunc} = useLayoutContext();

  const [loading, setLoading] = createSignal(false);
  const [workspace, setWorkspace] = createSignal<WorkspaceResponse>({} as WorkspaceResponse);
  const [permission, setPermission] = createSignal<ChatPermission>("read");
  const [permissionReady, setPermissionReady] = createSignal(false);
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
  const [retry, setRetry] = createSignal<string>();

  const {loginUser} = useLoginContext();

  let scrollRef: HTMLDivElement | undefined;
  let bottomRafId: number | undefined;
  let loadMoreAllowed = false;
  const rowRemeasureMap = new Map<string, () => void>();

  const registerRowRemeasure = (rowKey: string, fn: () => void) => {
    rowRemeasureMap.set(rowKey, fn);
  };

  const permissionFromMode = (mode: string): ChatPermission =>
    mode === "full" ? "full" : mode === "workspace_write" ? "edit" : "read";

  const normalizeWorkspacePath = (path: string): string =>
    path.replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();

  const resolveChatFilePath = (path: string): string => {
    const raw = path.trim();
    if (!raw) return "";
    const candidate = normalizeWorkspacePath(raw);
    const belongsToWorkspace = (workspace().path ?? []).some((root) => {
      const base = normalizeWorkspacePath(root);
      return base.length > 0
        && (candidate === base || candidate.startsWith(`${base}/`));
    });
    return belongsToWorkspace ? raw : "";
  };

  const openChatFile = (path: string) => {
    const resolved = resolveChatFilePath(path);
    if (!resolved) return;
    const name = resolved.split(/[\\/]/).filter(Boolean).pop() ?? resolved;
    setRightOpenFunc(true);
    emitOpenFile({
      name,
      path: resolved,
      type: "file",
      size: null,
      modified_at: null,
      children: null,
    });
  };

  const toolExecutionLoop = createToolExecutionLoop({
    client: () => serverApiClient,
    identity: () => {
      const user = loginUser();
      return {tenant_id: user?.tenant_id ?? "", user_id: user?.id ?? ""};
    },
    chatExecutor: sessionChatExecutor,
    sessionId: () => props.conversationId,
    workspaceId: () => workspace().id,
    sessionTitle: () => {
      const exist = messages().find((message) => message && message.role === "user");
      return exist && exist.content ? exist.content.slice(0, 10) : "New chat";
    }
  });

  const approveTool = async (
    tool: ChatTool,
    approved: boolean,
  ) => {
    try {
      await toolExecutionLoop.tool_approval(tool.id, approved, provider(), model(), thinkingLevel());
    } catch (e) {
      setConfigError(toErrorMessage(e))
    }
  };

  const loadSelectedOption = async (targetSessionId: string) => {
    setConfigError(null);
    setPermissionReady(false);
    try {
      const storeSessionConfig = readSessionConfig(targetSessionId);
      const sessionConfigResponse = await serverApiClient.sessionConfig.get({sessionId: targetSessionId});
      const workspaceResponse = await serverApiClient.workspace.get({id: sessionConfigResponse.workspace_id});

      setPermission(permissionFromMode(sessionConfigResponse.workspace_mode));
      setWorkspace(workspaceResponse);

      if (storeSessionConfig) {
        setProvider(storeSessionConfig.provider);
        setModel(storeSessionConfig.model);
        setThinkingLevel(storeSessionConfig.thinking_level);
      } else {
        setProvider("");
        setModel("");
        setThinkingLevel("");
      }

      // 先准备好 LLM 配置，再允许自动工具执行提交续跑请求。
      setPermissionReady(true);
    } catch (reason) {
      setConfigError(reason instanceof Error ? reason.message : String(reason));
    }
  };

  const scrollToBottomImmediate = () => {
    if (!scrollRef) return;
    scrollRef.scrollTop = Math.max(0, scrollRef.scrollHeight - scrollRef.clientHeight);
  };

  const cancelScheduledFollowBottom = () => {
    if (bottomRafId !== undefined) {
      cancelAnimationFrame(bottomRafId);
      bottomRafId = undefined;
    }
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

  const canRetryMessage = (msg: LocalChatMessage): boolean => {
    return Boolean(
      permission() &&
      provider() !== "" &&
      model() !== "" &&
      retry() &&
      retry() === msg.id &&
      msg.stop_flag !== true
    );
  };

  const retrySubmitMessage = async (msg: LocalChatMessage) => {
    try {
      await sessionChatExecutor.doRetrySubmitMessage({
        message:msg,
        session_id:props.conversationId,
        workspace_id:workspace().id,
        provider:provider(),
        model:model(),
        thinking_level:thinkingLevel(),
      })
    } catch (err) {
      setConfigError(toErrorMessage(err))
      console.error("Retry submit message failed:", {messageId: msg.id, err});
    }
  };

  const loadingHistoryList = async (targetSessionId: string, page = 1) => {
    if (historyLoading()) return;

    setHistoryLoading(true);
    const previousHeight = scrollRef?.scrollHeight ?? 0;
    const previousTop = scrollRef?.scrollTop ?? 0;

    try {
      const messageResponse = await serverApiClient.message.listTree({
        sessionId: targetSessionId,
        query: {
          page,
          page_size: pageSize(),
        },
      });

      // new chat
      if ((messageResponse.total ?? 0) < 1) {
        sessionChatExecutor.start();
        syncMessages();
        setHistoryLoading(false);
        return;
      } else {
        // not new chat, clean cache
        if (page == 1) {
          sessionChatExecutor.remove_session(targetSessionId);
        }
      }

      const rawServerMessages = new Map<string, MessageResponse>();
      for (const message of [
        ...(messageResponse.rows ?? []),
        ...(messageResponse.child ?? []),
      ]) {
        const key = String(message.message_id ?? message.id ?? "");
        if (key) rawServerMessages.set(key, message);
      }
      const serverMessagesRaw = [...rawServerMessages.values()].map(fromServerMessage);

      const processed = ([...messages(), ...serverMessagesRaw])
        .sort((left, right) =>
          messageTime(left.created) - messageTime(right.created));

      if (import.meta.env.VITE_DEBUG === "true") {
        console.log(processed);
      }
      setMessages(processed);

      if (page == 1 && (messageResponse.total ?? 0) > 0) {
        sessionChatExecutor.initLastPageMessages(targetSessionId, serverMessagesRaw);

        const last_msg = processed[processed.length - 1];
        if (last_msg.role == MessageRoles.USER) {
          setWaitingSse(true);
        } else if (last_msg.role == MessageRoles.ASSISTANT) {
          if (last_msg.status == MessageStatus.TOOL_CALLING) {
            setRetry(last_msg.id ?? "");
          }
        }
      }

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
    return messages();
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

    const nextList = [...old];
    const newMsgMap = new Map<string | number, LocalChatMessage>();
    let hasNewUserMessage = false;

    for (let i = 0; i < incomingMsgs.length; i++) {
      const inc = incomingMsgs[i];
      if (inc.message_id == null) continue;

      const status = inc.status;
      if (
        status == MessageStatus.CONNECTED ||
        status == MessageStatus.HEARTBEAT ||
        status == MessageStatus.DONE ||
        status == MessageStatus.ALL_MESSAGES
      ) {
        continue;
      }

      const existingIdx = oldIndexById.get(inc.message_id);

      if (existingIdx !== undefined) {
        const existing = nextList[existingIdx];
        nextList[existingIdx] = mergeIncrementalMessage(existing, inc);
        continue;
      }

      if (inc.role === MessageRoles.USER) {
        hasNewUserMessage = true;
      }

      const newMsg = newMsgMap.get(inc.message_id);
      newMsgMap.set(
        inc.message_id,
        newMsg ? mergeIncrementalMessage(newMsg, inc) : {...inc},
      );
    }

    nextList.push(...newMsgMap.values());

    const processed = nextList.sort(
      (left, right) => messageTime(left.created) - messageTime(right.created),
    );

    const lastProcessedMsg = processed.at(-1);
    if (lastProcessedMsg && lastProcessedMsg.role != MessageRoles.USER) {
      if (lastProcessedMsg.stop_flag === true) {
        setWaitingSse(false);
      }
    } else {
      setWaitingSse(true);
    }

    // 仅在用户发出新消息时恢复底部跟随；流式增量与工具更新期间保留用户上滚状态
    if (hasNewUserMessage) {
      setFollowBottom(true);
    }

    if (import.meta.env.VITE_DEBUG === "true") {
      console.log(processed);
    }

    setMessages(processed);
    setSseMsgCount((c) => c + 1);
  };

  const do_subscribe = () => {
    sessionChatExecutor.subscribe(props.conversationId, syncMessages);
  };

  const handleUserScrollInterrupt = () => {
    loadMoreAllowed = true;
    if (!scrollRef) return;
    const distanceToBottom =
      scrollRef.scrollHeight - scrollRef.clientHeight - scrollRef.scrollTop;
    if (distanceToBottom > 16) {
      setFollowBottom(false);
      cancelScheduledFollowBottom();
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
    () => [rows().length, loading(), followBottom()] as const,
    ([len, ready, follow]) => {
      if (len > 0 && ready && follow) {
        scheduleFollowBottom();
      }
    }
  );

  createEffect(
    () => [sseMsgCount(), followBottom()] as const,
    ([count, follow]) => {
      if (count > 0 && follow) {
        scheduleFollowBottom();
      }
    }
  );

  onSettled(() => {
    cancelScheduledFollowBottom();
    measuredHeightCache.clear();
    rowRemeasureMap.clear();
    setMessages([]);
    setPageNum(0);
    setHasMore(false);
    setRetry(undefined);
    setSessionId(props.conversationId);
    setLoading(false);
    setFollowBottom(true);
    void Promise.all([
      loadSelectedOption(props.conversationId),
      loadingHistoryList(props.conversationId, 1),
    ])
      .then(() => {
        setLoading(true);
        do_subscribe();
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
    cancelScheduledFollowBottom();
    rowRemeasureMap.clear();
  });

  return (
    <>
      <Show when={configError()}>
      {(message) => (
        <MessageTips
          type="error"
          message={message()}
          duration={5000}
          onClose={() => setConfigError(null)}
        />
      )}
    </Show>
      <Show when={rows()}>
        <div
          class="h-full overflow-y-auto pt-4 pr-4 pl-4"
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
                      onRegisterRemeasure={registerRowRemeasure}
                    >
                      <Switch>
                        <Match when={current().role === MessageRoles.USER}>
                          <ChatUserMessage
                            content={current().content}
                            createdAt={messageDate(current().created)}
                          />
                        </Match>
                        <Match when={current().role === MessageRoles.ASSISTANT}>
                          <StreamingAssistantMessage
                            messageKey={rowKey()}
                            content={current().content}
                            createdAt={messageDate(current().created)}
                            streaming={false}
                            status={current().status}
                            toolCalls={current().tool_calls}
                            toolCallMessages={current().tool_call_messages}
                            thinkingMessages={current().thinking_messages}
                            onApproveTool={(tool) => approveTool(tool, true)}
                            onRejectTool={(tool) => approveTool(tool, false)}
                            onFileOpen={openChatFile}
                            onLayoutChange={() => {
                              rowRemeasureMap.get(rowKey())?.();
                            }}
                            onRetry={
                              canRetryMessage(current())
                                ? () => {
                                  void retrySubmitMessage(current());
                                }
                                : undefined
                            }
                          />
                        </Match>
                      </Switch>
                    </MeasuredRow>
                  );
                }}
              </For>
              <Show when={waitingSse()}>
                <div class="flex justify-start px-1 py-1">
                  <div
                    role="status"
                    aria-label="正在生成"
                    class="grid h-8 w-8 place-items-center text-indigo-500"
                  >
                    <ThreeDotsLoadingIcon class="h-6 w-6" />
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
                    waitingSse={waitingSse}
                    selectedThinkingLevel={thinkingLevel()}
                    onConfigSaved={() => {
                      const saved = readSessionConfig(sessionId());
                      if (!saved) return;
                      setProvider(saved.provider);
                      setModel(saved.model);
                      setThinkingLevel(saved.thinking_level);
                    }}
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
