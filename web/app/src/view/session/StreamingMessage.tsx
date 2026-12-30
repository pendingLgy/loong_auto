import {
  ChatAssistantMessage,
  ChatToolApproval,
  ChatToolList,
  type ChatTool,
  ChatToolCallStatus
} from "@loong/ui";
import {MessageStatus, ToolCall, ToolRunStatusEnum} from "@loong/web-api";

import type {LocalChatMessage} from "../../runtime/session";

import {toChatTools} from "../../runtime/session/sse-message-util";
import {createEffect, createSignal, onCleanup} from "solid-js";

interface StreamingAssistantMessageProps {
  messageKey: string;
  content: string;
  createdAt: string;
  streaming: boolean;
  status?: string;
  toolCalls?: ToolCall[] | null;
  toolCallMessages?: LocalChatMessage[] | null;
  thinkingMessages?: LocalChatMessage[] | null;
  onApproveTool?: (tool: ChatTool) => void | Promise<void>;
  onRejectTool?: (tool: ChatTool) => void | Promise<void>;
  onFileOpen?: (path: string) => void;
  onRetry?: () => undefined | void | Promise<void>;
  onTick?: () => void;
  onLayoutChange?: () => void;
}

const shownLengthCache = new Map<string, number>();

/** 按 SSE 增量逐字显示助手消息。 */
export function StreamingAssistantMessage(props: StreamingAssistantMessageProps) {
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

  const tools = () => toChatTools(props.toolCalls, props.toolCallMessages);
  const currentTool = () => props.status === MessageStatus.TOOL_CALLING
    ? tools()
      .filter((tool) => tool.toolCallStatus === ToolRunStatusEnum.RUNNING)
      .map((tool) => tool.description || tool.name)
      .join("、")
    : undefined;

  const thinkingMessages = () =>
    props.thinkingMessages
      ?.filter((m) => m.content && m.content.length > 0)
      ?.map((message) => ({
        id: String(message.id ?? message.message_id ?? ""),
        content: message.content,
        created: message.created,
      }));

  return (
    <div class="flex w-full min-w-0 flex-col">
      <ChatToolList
        scopeKey={props.messageKey}
        currentTool={currentTool()}
        tools={tools()}
        thinkingMessages={thinkingMessages()}
        onLayoutChange={props.onLayoutChange}
      />
      <ChatToolApproval
        tools={tools()}
        onApprove={props.onApproveTool}
        onReject={props.onRejectTool}
      />
      <ChatAssistantMessage
        content={shown()}
        onRetry={props.onRetry}
        createdAt={props.createdAt}
        onFileOpen={props.onFileOpen}
      />
    </div>
  );
}
