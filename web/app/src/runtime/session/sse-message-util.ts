import type {LocalChatMessage} from "./types";
import type {MessageResponse, WorkspaceResponse} from "@loong/web-api";
import {useLocaleContext} from "../../context/LocaleContext";
import {useServerContext} from "../../context/ServerContext";
import {useLoginContext} from "../../context/LoginContext";
import {useSessionContext} from "../../context/SessionContext";
import {createSignal} from "solid-js";
import type {ChatPermission, ChatTool} from "@loong/ui";

const messageIdOf = (message: LocalChatMessage) =>
  message.message_id ?? message.id;

const callKey = (call: Record<string, unknown>, index: number) =>
  String(call.id ?? call.tool_call_id ?? `tool-${index}`);

const mergeArrayByKey = (
  parent: Array<Record<string, unknown>> | null | undefined,
  child: Array<Record<string, unknown>> | null | undefined,
) => {
  if (!parent?.length) return child ?? null;
  if (!child?.length) return parent;

  const merged = new Map<string, Record<string, unknown>>();
  parent.forEach((item, index) => merged.set(callKey(item, index), item));
  child.forEach((item, index) => {
    const key = callKey(item, index);
    if (!merged.has(key)) merged.set(key, item);
  });
  return [...merged.values()];
};

const markExecutedToolCalls = (message: LocalChatMessage) => {
  const resultIds = new Set(
    (message.tool_call_messages ?? [])
      .map((result) => result.tool_call_id)
      .filter((id): id is string => typeof id === "string"),
  );

  const mark = (calls: Array<Record<string, unknown>> | null | undefined) =>
    calls?.map((call) => {
      const id = String(call.id ?? call.tool_call_id ?? "");
      return id && resultIds.has(id) ? {...call, executed: true} : call;
    }) ?? null;

  if (message.tool_calls) message.tool_calls = mark(message.tool_calls);
  if (message.remote_tool_calls) {
    message.remote_tool_calls = mark(message.remote_tool_calls);
  }
};

/**
 * 按 parent_message_id 合并子消息：
 * 1. assistant 且没有 tool_calls：内容追加到父消息；
 * 2. assistant 且有 tool_calls：工具字段合并到父消息；
 * 3. 没有父消息或不是 assistant 的消息保持原样。
 */
export function mergeMessagesByParent(
  source: LocalChatMessage[],
): LocalChatMessage[] {
  const messages = source.map((message) => ({
    ...message,
    tool_calls: message.tool_calls ? [...message.tool_calls] : null,
    remote_tool_calls: message.remote_tool_calls
      ? [...message.remote_tool_calls]
      : message.remote_tool_calls,
    tool_call_messages: message.tool_call_messages
      ? [...message.tool_call_messages]
      : message.tool_call_messages,
  }));
  const byId = new Map<string, LocalChatMessage>();

  for (const message of messages) {
    const id = messageIdOf(message);
    if (id) byId.set(id, message);
  }

  const mergedIds = new Set<string>();

  for (const child of messages) {
    if (child.role !== "assistant" || !child.parent_message_id) continue;

    const parent = byId.get(child.parent_message_id);
    if (!parent || parent === child) continue;

    if (!child.tool_calls?.length) {
      parent.content += child.content;
    } else {
      parent.tool_calls = mergeArrayByKey(parent.tool_calls, child.tool_calls);
      parent.remote_tool_calls = mergeArrayByKey(
        parent.remote_tool_calls,
        child.remote_tool_calls ?? child.tool_calls,
      ) as Array<Record<string, unknown>> | null;
      parent.tool_call_messages = mergeArrayByKey(
        parent.tool_call_messages,
        child.tool_call_messages,
      ) as Array<Record<string, unknown>> | null;
    }

    const childId = messageIdOf(child);
    if (childId) mergedIds.add(childId);
  }

  return messages
    .filter((message) => {
      const id = messageIdOf(message);
      return !id || !mergedIds.has(id);
    })
    .map((message) => {
      markExecutedToolCalls(message);
      return message;
    });
}


/** 将 tool 子消息结果挂到 parent_message_id 对应消息的 tool_call_messages。 */
export const collectParentToolResults = (list: LocalChatMessage[]) => {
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


export const fromServerMessage = (message: MessageResponse): LocalChatMessage => ({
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
