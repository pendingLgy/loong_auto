import {For, Show, createEffect, createSignal, onCleanup} from "solid-js";
import type {MessageResponse} from "@loong/web-api";
import {ChatAssistantMessage, ChatUserMessage} from "@loong/ui";

import {useLocaleContext} from "../../context/LocaleContext";
import {useServerContext} from "../../context/ServerContext";
import {ComposePromptEdit} from "./ComposePromptEdit";

export interface ChatPanelProps {
  conversationId?: string;
}

/** 对话主面板；按动态路由中的对话 ID 加载消息。 */
export function ChatPanel(props: ChatPanelProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
  const [messages, setMessages] = createSignal<MessageResponse[]>([]);
  const [loading, setLoading] = createSignal(false);
  const [error, setError] = createSignal<string | null>(null);
  let requestId = 0;

  createEffect(
    () => props.conversationId,
    (conversationId) => {
      const currentRequest = ++requestId;
      if (!conversationId) {
        setMessages([]);
        setLoading(false);
        setError(null);
        return;
      }

      setLoading(true);
      setError(null);
      void serverApiClient().message.list({
        sessionId: conversationId,
        params: {page: 1, page_size: 100},
      }).then((result) => {
        if (currentRequest === requestId) setMessages(result.rows ?? []);
      }).catch((reason) => {
        if (currentRequest === requestId) {
          setMessages([]);
          setError(reason instanceof Error ? reason.message : String(reason));
        }
      }).finally(() => {
        if (currentRequest === requestId) setLoading(false);
      });
    },
  );

  onCleanup(() => {
    requestId += 1;
  });

  return (
    <div class="flex h-full min-h-0 flex-col">
      <div class="min-h-0 flex-1 overflow-y-auto p-4">
        <Show
          when={messages().length}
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
          <div class="mx-auto flex w-full max-w-3xl flex-col gap-5">
            <For each={messages()}>
              {(message) => (
                message.role === "user"
                  ? (
                    <ChatUserMessage
                      content={message.content ?? ""}
                      createdAt={message.created ?? new Date().toISOString()}
                    />
                  )
                  : (
                    <ChatAssistantMessage
                      content={message.content ?? ""}
                      createdAt={message.created ?? new Date().toISOString()}
                    />
                  )
              )}
            </For>
          </div>
        </Show>
      </div>

      <div class="shrink-0">
        <div class="mx-auto w-full max-w-3xl">
          <ComposePromptEdit conversationId={props.conversationId} />
        </div>
      </div>
    </div>
  );
}
