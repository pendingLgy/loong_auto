import {LocalChatMessage} from "./types";
import {MessageResponse, MessageRoles, MessageStatus, type ToolCall} from "@loong/web-api";
import type {ChatTool, ChatToolCallStatus, ChatToolStatus} from "@loong/ui";


const callKey = (call: ToolCall, index: number) =>
  String(call.id ?? `tool-${index}`);

export const mergeToolCallsByKey = (
  parent: ToolCall[] | null | undefined,
  child: ToolCall[] | null | undefined,
) => {
  if (!parent?.length) return child ?? null;
  if (!child?.length) return parent;

  const merged = new Map<string, ToolCall>();
  parent.forEach((item, index) => merged.set(callKey(item, index), item));
  child.forEach((item, index) => {
    const key = callKey(item, index);
    const previous = merged.get(key);
    merged.set(key, previous ? {...previous, ...item} : item);
  });
  return [...merged.values()];
};


export const toLocalToolResult = (
  child: LocalChatMessage,
): LocalChatMessage => ({
  id: child.id,
  message_id: child.id,
  parent_message_id: child.parent_message_id,
  session_id: child.session_id,
  model: null,
  created: child.created,
  role: MessageRoles.TOOL,
  finish_reason: null,
  status: child.status,
  content: child.content,
  tool_calls: null,
  tool_call_messages: null,
  remote_tool_calls: null,
  tool_call_id: child.tool_call_id,
  run_status: child.run_status ?? null,
  approval_status: child.approval_status ?? null,
  history: true,
  streaming: false,
});


export const mergeToolMessageArray = (
  parent: LocalChatMessage[] | null | undefined,
  child: LocalChatMessage[] | null | undefined,
) => {
  if (!parent?.length) return child ?? null;
  if (!child?.length) return parent;

  const merged = new Map<string, LocalChatMessage>();
  parent.forEach((item, index) => {
    merged.set(String(item.id ?? item.tool_call_id ?? index), item);
  });
  child.forEach((item, index) => {
    const key = String(item.id ?? item.tool_call_id ?? index);
    const previous = merged.get(key);
    merged.set(key, previous ? {...previous, ...item} : item);
  });
  return [...merged.values()];
};


const mergeListByKey = <T,>(
  current: T[] | null | undefined,
  incoming: T[] | null | undefined,
  keyOf: (item: T, index: number) => string,
): T[] | null => {
  if (!current?.length) return incoming ?? null;
  if (!incoming?.length) return current;

  const merged = new Map<string, T>();
  current.forEach((item, index) => merged.set(keyOf(item, index), item));
  incoming.forEach((item, index) => {
    const key = keyOf(item, index);
    const previous = merged.get(key);
    merged.set(key, previous ? ({...previous, ...item} as T) : item);
  });
  return [...merged.values()];
};

/** 合并增量消息时保留工具调用与工具结果字段。 */
export const mergeIncrementalMessage = (
  base: LocalChatMessage,
  incoming: LocalChatMessage,
): LocalChatMessage => ({
  ...base,
  ...incoming,
  content: incoming.content,
  status: incoming.status,
  tool_calls: mergeListByKey(
    base.tool_calls,
    incoming.tool_calls,
    (call) => String(call.id ?? ""),
  ),
  remote_tool_calls: mergeListByKey(
    base.remote_tool_calls,
    incoming.remote_tool_calls,
    (call) => String(call.id ?? ""),
  ),
  tool_call_messages: mergeListByKey(
    base.tool_call_messages,
    incoming.tool_call_messages,
    (message) => String(message.id ?? message.tool_call_id ?? ""),
  ),
  thinking_messages: mergeListByKey(
    base.thinking_messages,
    incoming.thinking_messages,
    (message) => String(message.id ?? ""),
  ),
});


export const formatToolArguments = (value: unknown): string => {
  if (typeof value === "string") return value;
  if (value === undefined || value === null) return "";
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
};

export const toChatTools = (
  toolCalls: ToolCall[] | null | undefined,
  toolCallMessages: LocalChatMessage[] | null | undefined = null,
): ChatTool[] => {
  const resultMessages = new Map(
    (toolCallMessages ?? [])
      .filter((message) => message.tool_call_id)
      .map((message) => [message.tool_call_id as string, message]),
  );

  return (toolCalls ?? []).map((call, index) => {
    const raw = call as ToolCall & {function?: Record<string, unknown>};
    const fn = raw.function;
    const args = (call.arguments ?? fn?.arguments) as
      Record<string, unknown> | undefined;

    const resultMessage = resultMessages.get(String(call.id ?? ""));
    const toolCallStatus: ChatToolCallStatus = resultMessage
      ? ((resultMessage.run_status as ChatToolCallStatus | undefined) ?? "success")
      : "pending";
    const approvalStatus: ChatToolStatus | undefined =
      resultMessage?.approval_status as ChatToolStatus | undefined;

    return {
      id: String(call.id ?? fn?.name ?? `tool-${index}`),
      name: String(call.name ?? fn?.name ?? "tool"),
      description: typeof args?.description === "string"
        ? args.description
        : undefined,
      content: formatToolArguments(args),
      result: resultMessage?.content,
      created: resultMessage?.created ?? null,
      dangerous: args?.dangerous === true,
      toolCallStatus: toolCallStatus,
      status: approvalStatus,
    };
  });
};

export const fromServerMessage = (message: MessageResponse): LocalChatMessage => ({
  id: message.message_id ?? message.id,
  message_id: message.message_id ?? message.id,
  parent_message_id: message.parent_message_id ?? null,
  session_id: message.session_id,
  model: message.model,
  created: message.created ? Math.floor(messageTime(message.created)) : null,
  role: message.role ?? "assistant",
  finish_reason: message.finish_reason ?? null,
  status: message.status ?? "stop",
  content: message.content ?? "",
  reasoning: null,
  thinking_messages: (message.thinking_messages as unknown as LocalChatMessage[] | null) ?? null,
  tool_calls: message.tool_calls,
  tool_call_messages: message.tool_call_messages as unknown as LocalChatMessage[] | null,
  remote_tool_calls: message.remote_tool_calls,
  tool_call_id: message.tool_call_id,
  approval_status: message.approval_status ?? null,
  run_status: message.run_status ?? null,
  tool_tasks: message.tool_tasks ?? null,
  stop_flag: message.stop_flag ?? undefined,
  history: true,
  streaming: false,
});

export const messageTime = (value: string | number | null) => {
  if (!value) return 0;
  const numeric = Number(value);
  if (!Number.isNaN(numeric)) {
    return numeric < 1_000_000_000_000 ? numeric * 1000 : numeric;
  }
  const time = Date.parse(String(value));
  return Number.isNaN(time) ? 0 : time;
};

export const messageDate = (value: string | number | null) => {
  const time = messageTime(value);
  return time ? new Date(time).toISOString() : new Date().toISOString();
};


let fallbackSeq = 0;

function fallbackId(): string {
  fallbackSeq = (fallbackSeq + 1) % 0xffff;
  const rand = Math.random().toString(36).slice(2, 10);
  return `${Date.now().toString(36)}-${fallbackSeq.toString(36)}-${rand}`;
}

export function newId(prefix: string | null): string {
  const uuid =
    typeof globalThis.crypto !== "undefined" &&
    typeof globalThis.crypto.randomUUID === "function"
      ? globalThis.crypto.randomUUID()
      : fallbackId();

  return prefix ? `${prefix}-${uuid}` : uuid;
}
