import type {LocalChatMessage} from "./types";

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
