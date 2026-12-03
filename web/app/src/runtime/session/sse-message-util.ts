import {ChatExecutor, ChatExecutorOptions, LocalChatMessage, PendingChatMessage} from "./types";
import type {MessageResponse, WorkspaceResponse} from "@loong/web-api";
import type {ChatPermission, ChatTool} from "@loong/ui";
import {ChatStorage, createChatStorage} from "./storage";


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
    const previous = merged.get(key);
    merged.set(key, previous ? {...previous, ...item} : item);
  });
  return [...merged.values()];
};


/** 按 parent_message_id 分组，返回 parent -> children。 */
export function groupMessagesByParent(
  messages: LocalChatMessage[],
): Map<string, LocalChatMessage[]> {
  const groups = new Map<string, LocalChatMessage[]>();

  for (const message of messages) {
    const parentId = message.parent_message_id;
    if (!parentId) continue;

    const children = groups.get(parentId);
    if (children) children.push(message);
    else groups.set(parentId, [message]);
  }

  return groups;
}

const appendToolResult = (
  parent: LocalChatMessage,
  child: LocalChatMessage,
) => {
  const result = {
    id: child.id,
    role: "tool",
    status: child.status,
    content: child.content,
    tool_call_id: child.tool_call_id,
    created: child.created,
  };
  const results = [...(parent.tool_call_messages ?? [])];
  const index = results.findIndex((item) =>
    (child.id && String(item.id ?? "") === String(child.id))
    || (child.tool_call_id
      && String(item.tool_call_id ?? "") === String(child.tool_call_id)));

  if (index >= 0) results[index] = result;
  else results.push(result);
  parent.tool_call_messages = results;
};

/**
 * 双循环构建 Map<parent, childs>，再按父子关系拼接消息。
 */
export function assembleMessagesByParent(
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


  const parentSet = new Set<LocalChatMessage>();
  const childrenMaps = new Map<string, LocalChatMessage[]>();

  for (const parent of messages) {
    const parentId = parent.message_id ?? parent.id;
    if (!parentId) continue;

    if(!parent.parent_message_id) {
      parentSet.add(parent)
    }

    const children: LocalChatMessage[] = [];
    for (const child of messages) {
      if (child.parent_message_id === parentId && child !== parent) {
        children.push(child);
      }
    }

    if (children) childrenMaps.set(parentId, children);
  }

  const consumed = new Set<LocalChatMessage>();
  parentSet.forEach((parent =>{
    const messageId = parent.message_id
    if (!messageId) return

    const childs = childrenMaps.get(messageId)
    if (!childs || childs.length < 1){
      consumed.add(parent)
      return;
    }

    for (const child of childs) {
      if (child.role === "tool") {
        appendToolResult(parent, child);
      } else if (child.role === "assistant") {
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
      }
    }

    consumed.add(parent)
  }))

  return [...consumed].map((message) => {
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


export function newId(prefix: string | null): string {
  if (prefix) {
    return `${prefix}-${crypto.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`}`;
  } else {
    return `${crypto.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`}`;
  }
}

export function errorMessage(reason: unknown): string {
  return reason instanceof Error ? reason.message : String(reason);
}
