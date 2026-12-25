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
  tool_call_status: child.tool_call_status ?? child.run_status ?? null,
  approval_status: child.approval_status ?? null,
  run_status: child.run_status ?? null,
  history: true,
  streaming: false,
});

export const markToolSubmitFlag = (message: LocalChatMessage) => {
  if (message.tool_call_messages && message.tool_calls) {
    message.tool_all_submit_flag = message.tool_call_messages?.length >= message.tool_calls?.length
  }
}

export const findWaitingExecuteToolCalls = (toolMsg: LocalChatMessage): ToolCall[] => {
  const resultIds = new Set(
    (toolMsg.tool_call_messages ?? [])
      .map((result) => result.tool_call_id)
      .filter((id): id is string => typeof id === "string"),
  );

  return (toolMsg.remote_tool_calls ?? []).filter(
    (tool) => typeof tool.id === "string" && !resultIds.has(tool.id),
  )
};

const appendToolResult = (
  parent: LocalChatMessage,
  child: LocalChatMessage,
) => {
  const result = toLocalToolResult(child);
  const results = [...(parent.tool_call_messages ?? [])];
  const index = results.findIndex((item) =>
    (child.id && String(item.id ?? "") === String(child.id))
    || (child.tool_call_id
      && String(item.tool_call_id ?? "") === String(child.tool_call_id)));

  if (index >= 0) results[index] = result;
  else results.push(result);

  parent.tool_call_messages = results;
};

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

export const dedupeMessagesById = (source: LocalChatMessage[]): LocalChatMessage[] => {
  const seen = new Map<LocalChatMessage["id"], LocalChatMessage>();
  for (const msg of source) {
    if (!seen.has(msg.id)) {
      seen.set(msg.id, msg);
    }
  }
  return Array.from(seen.values());
};

/**
 * 双循环构建 Map<parent, childs>，再按父子关系拼接消息。
 */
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

    if (!parent.parent_message_id) {
      parentSet.add(parent);
    }

    const children: LocalChatMessage[] = [];
    for (const child of messages) {
      if (child.parent_message_id === parentId && child !== parent) {
        children.push(child);
      }
    }

    if (children) childrenMaps.set(parentId, children);
  }

  const mergeChildren = (parent: LocalChatMessage) => {
    const messageId = parent.message_id ?? parent.id;
    if (!messageId) return;

    const childs = childrenMaps.get(messageId);
    if (!childs?.length) return;

    for (const child of childs) {
      // 先合并更深层的子消息，保证最终 assistant 已带上工具结果/thinking。
      mergeChildren(child);

      if (child.status === MessageStatus.THINKING_START
        || child.status === MessageStatus.THINKING_ITEM_START
        || child.status === MessageStatus.THINKING_ITEM_DELTA
        || child.status === MessageStatus.THINKING_ITEM_END
        || child.status === MessageStatus.THINKING_END) {
        parent.reasoning = [parent.reasoning, child.content]
          .filter((value): value is string => Boolean(value && value.trim()))
          .join("\n");
        const thinkingById = new Map<string, LocalChatMessage>();
        for (const item of [...(parent.thinking_messages ?? []), child]) {
          thinkingById.set(
            String(item.message_id ?? item.id ?? ""),
            item,
          );
        }
        parent.thinking_messages = [...thinkingById.values()];
        continue;
      }

      if (child.role === MessageRoles.TOOL) {
        appendToolResult(parent, child);
      }
      else if (child.role === MessageRoles.ASSISTANT) {
        if (!child.tool_calls?.length) {
          if (child.status == MessageStatus.STOP) {
            parent.stop_messages = [...(parent.stop_messages ?? []), child];
            parent.stop_flag = true;
          }
          if (child.content) parent.content = child.content;
          if (child.reasoning) parent.reasoning = child.reasoning;
          if (child.thinking_messages?.length) {
            parent.thinking_messages = [...(parent.thinking_messages ?? []), ...child.thinking_messages];
          }
        } else {
          parent.tool_calls = mergeToolCallsByKey(parent.tool_calls, child.tool_calls);
          parent.remote_tool_calls = mergeToolCallsByKey(parent.remote_tool_calls, child.remote_tool_calls);
          parent.tool_call_messages = mergeToolMessageArray(parent.tool_call_messages, child.tool_call_messages);
          if (child.reasoning) parent.reasoning = child.reasoning;
          if (child.thinking_messages?.length) {
            parent.thinking_messages = [...(parent.thinking_messages ?? []), ...child.thinking_messages];
          }
        }
      }
    }
  };

  const consumed = new Set<LocalChatMessage>();
  parentSet.forEach((parent) => {
    mergeChildren(parent);
    consumed.add(parent);
  });

  return [...consumed].map((message) => {
    return message;
  });
}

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
      ? ((resultMessage.tool_call_status as ChatToolCallStatus | undefined)
        ?? (resultMessage.run_status as ChatToolCallStatus | undefined)
        ?? "success")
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
  tool_call_status: message.run_status ?? null,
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
