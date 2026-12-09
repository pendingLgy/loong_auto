import {AddMessageRequest, ToolInfoResponse} from "@loong/web-api";
import type {ApiClient} from "../http";

import type {ChatExecutor, LocalChatMessage} from "./types";
import {MessageRoles, MessageStatus} from "@loong/web-api";
import {newId} from "./sse-message-util";

export interface ToolExecutionLoopOptions {
  client: () => ApiClient;
  chatExecutor: ChatExecutor;
  sessionId: () => string;
  identity: () => {tenant_id: string; user_id: string};
  workspaceId: () => string;
  sessionTitle: () => string;
  onToolExecuted?: (
    message: LocalChatMessage,
    toolId: string,
    result: ToolInfoResponse,
  ) => void;
}

export interface ToolExecutionLoop {
  /** 记录一个工具的审批结果；同一消息的所有工具都处理完后提交云端。 */
  resolve: (
    message: LocalChatMessage,
    toolId: string,
    approved: boolean,
    provider: string,
    model: string,
  ) => Promise<void>;
  /** 按工作区权限自动执行不需要人工确认的工具。 */
  autoExecute: (
    message: LocalChatMessage,
    permission: "read" | "edit" | "full",
    provider: string,
    model: string,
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

  const attempted = new Set<string>();

  const runTool = async (
    message: LocalChatMessage,
    toolId: string,
    approved: boolean,
    provider: string,
    model: string,
  ) => {
    const sessionId = options.sessionId();
    if (!sessionId) return;

    const response = await options.client().tools.approve({
      sessionId,
      toolId,
      request: {approved},
    });

    options.onToolExecuted?.(message, toolId, response);

    const toolInfoList: ToolInfoResponse[] = await options.client().tools.results({
      sessionId,
      parent_message_id: message.id ?? message.message_id ?? "",
    });

    const allToolCount = toolInfoList.length
    const doneToolCount = toolInfoList.reduce(
      (count, toolInfo) => count + (toolInfo.status !== "pending" ? 1 : 0),
      0,
    );
    if (allToolCount < 1 || allToolCount > doneToolCount){
      return
    }

    const identity = options.identity();
    const request: AddMessageRequest = {
        tenant_id: identity.tenant_id,
        user_id: identity.user_id,
        workspace_id: options.workspaceId(),
        session_id: sessionId,
        parent_message_id: message.id ?? message.message_id ?? "",
        session_title: options.sessionTitle(),
        llm: {
          provider,
          model,
        },
        tools: [],
        messages: toolInfoList
          .filter((toolInfo) => toolInfo.status !== "pending")
          .map((toolInfo) => ({
            id: toolInfo.tool_call_id,
            parent_message_id: toolInfo.parent_message_id,
            role: MessageRoles.TOOL,
            status: MessageStatus.TOOL_CALLED,
            content: toolInfo.content,
            tool_call_id: toolInfo.tool_call_id,
          })),
    };

    options.chatExecutor.start()
    await options.client().events.submit({sessionId, request});
  };

  const resolve = (
    message: LocalChatMessage,
    toolId: string,
    approved: boolean,
    provider: string,
    model: string,
  ) => runTool(message, toolId, approved, provider, model);

  const autoExecute = async (
    message: LocalChatMessage,
    permission: "read" | "edit" | "full",
    provider: string,
    model: string,
  ) => {
    const key = messageKey(message);
    const resolvedIds = new Set(
      (message.tool_call_messages ?? [])
        .map((toolMessage) => toolMessage.tool_call_id)
        .filter((id): id is string => typeof id === "string"),
    );

    for (const call of remoteCallsOf(message)) {
      const toolId = String(call.id ?? "");
      if (!toolId || resolvedIds.has(toolId)) continue;
      if (attempted.has(`${key}:${toolId}`)) continue;

      const dangerous = Boolean(
        (call.arguments as Record<string, unknown> | undefined)?.dangerous,
      );
      if (permission === "edit" && dangerous) continue;

      attempted.add(`${key}:${toolId}`);
      await runTool(message, toolId, true, provider, model);
    }
  };

  return {resolve, autoExecute};
}
