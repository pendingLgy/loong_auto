import type {AddMessageRequest, ToolApprovalResponse} from "@loong/web-api";
import type {ApiClient} from "../http";

import type {ChatExecutor, LocalChatMessage} from "./types";

export interface ToolExecutionLoopOptions {
  client: () => ApiClient;
  chatExecutor: ChatExecutor;
  sessionId: () => string;
  identity: () => {tenant_id: string; user_id: string};
  workspaceId: () => string;
  sessionTitle: () => string;
  provider: () => string;
  model: () => string;
}

export interface ToolExecutionLoop {
  /** 记录一个工具的审批结果；同一消息的所有工具都处理完后提交云端。 */
  resolve: (
    message: LocalChatMessage,
    toolId: string,
    approved: boolean,
  ) => Promise<void>;
}

const messageKey = (message: LocalChatMessage) =>
  message.message_id ?? message.id ?? `${message.role}-${message.created}`;

const remoteCallsOf = (message: LocalChatMessage) =>
  (message.remote_tool_calls?.length
    ? message.remote_tool_calls
    : message.tool_calls ?? []);

/** 移除仅用于前端渲染的字段，避免提交给云端时触发额外字段校验。 */
const toApiToolCalls = (
  calls: Array<Record<string, unknown>> | null | undefined,
) => calls?.map((call) => {
  const {executed: _executed, ...apiCall} = call;
  return apiCall;
}) ?? null;

/** 用户审批后执行工具，并把 assistant + tool 消息重新提交给云端继续 Loop。 */
export function createToolExecutionLoop(
  options: ToolExecutionLoopOptions,
): ToolExecutionLoop {
  const results = new Map<string, Map<string, ToolApprovalResponse>>();
  const submitted = new Set<string>();

  const resolve = async (
    message: LocalChatMessage,
    toolId: string,
    approved: boolean,
  ) => {
    const sessionId = options.sessionId();
    if (!sessionId) return;

    const response = await options.client().tools.approve({
      sessionId,
      toolId,
      request: {approved},
    });

    const key = messageKey(message);
    let completed = results.get(key);
    if (!completed) {
      completed = new Map();
      results.set(key, completed);
    }
    completed.set(toolId, response);

    const calls = remoteCallsOf(message);
    const allCalls = message.tool_calls ?? calls;

    const toolMessages = new Map<string, ToolApprovalResponse>();
    for (const toolMessage of message.tool_call_messages ?? []) {
      const callId = toolMessage.tool_call_id;
      if (typeof callId !== "string") continue;
      toolMessages.set(callId, toolMessage as unknown as ToolApprovalResponse);
    }
    for (const [callId, toolMessage] of completed) {
      toolMessages.set(callId, toolMessage);
    }

    // 必须等到本次 assistant 消息中的全部工具都有结果，才允许提交云端。
    const allResolved = allCalls.every((call) =>
      toolMessages.has(String(call.id ?? call.tool_call_id ?? "")));

    if (!allResolved || submitted.has(key)) return;

    submitted.add(key);
    const orderedToolMessages = allCalls
      .map((call) => toolMessages.get(String(call.id ?? call.tool_call_id ?? "")))
      .filter((toolMessage): toolMessage is ToolApprovalResponse =>
        Boolean(toolMessage));

    const identity = options.identity();
    const request: AddMessageRequest = {
        tenant_id: identity.tenant_id,
        user_id: identity.user_id,
        workspace_id: options.workspaceId(),
        session_id: sessionId,
        parent_message_id: message.id,
        session_title: options.sessionTitle(),
        llm: {
          provider: options.provider(),
          model: options.model(),
        },
        tools: [],
        messages: [
          {
            id: message.id,
            model: message.model,
            created: message.created,
            role: "assistant",
            finish_reason: message.finish_reason,
            status: message.status,
            content: message.content,
            tool_calls: toApiToolCalls(message.tool_calls),
          },
          ...orderedToolMessages.map((toolMessage) => ({...toolMessage})),
        ],
    };

    options.chatExecutor.start()
    await options.client().events.submit({sessionId, request});
  };

  return {resolve};
}
