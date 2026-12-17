import {AddMessageRequest, MessageRoles, MessageStatus, ToolInfoResponse} from "@loong/web-api";

import {LocalChatMessage} from "./types";
import {findWaitingExecuteToolCalls} from "./sse-message-util";
import {ChatExecutor, ChatIdentity} from "./executor";
import {ServerApiClient} from "../http/http-executor";

export interface ToolExecutionLoopOptions {
  client: () => ServerApiClient;
  chatExecutor: ChatExecutor;
  sessionId: () => string;
  workspaceId: () => string;
  sessionTitle: () => string;
  identity: () => ChatIdentity;
}

export interface ToolExecutionLoop {
  /** 记录一个工具的审批结果；同一消息的所有工具都处理完后提交云端。 */
  resolve: (
    message: LocalChatMessage,
    toolId: string,
    approved: boolean,
    provider: string,
    model: string,
    thinking_level?: string | null
  ) => Promise<void>;
  /** 按工作区权限自动执行不需要人工确认的工具。 */
  autoExecute: (
    message: LocalChatMessage,
    permission: "read" | "edit" | "full",
    provider: string,
    model: string,
    thinking_level?: string | null
  ) => Promise<void>;
  /** 清除当前消息的工具去重记录后重新执行（重试按钮使用）。 */
  retry: (
    message: LocalChatMessage,
    permission: "read" | "edit" | "full",
    provider: string,
    model: string,
    thinking_level?: string | null,
  ) => Promise<void>;
}

const messageKey = (message: LocalChatMessage) =>
  message.message_id ?? message.id ?? `${message.role}-${message.created}`;


/** 用户审批后执行工具，并把 assistant + tool 消息重新提交给云端继续 Loop。 */
export function createToolExecutionLoop(
  options: ToolExecutionLoopOptions,
): ToolExecutionLoop {

  const attempted = new Set<string>();

  const submitAllTollDoneMsg = async (
    sessionId: string, messageId: string, provider: string,
    model: string,
    thinking_level?: string | null
  ) => {
    const toolInfoList: ToolInfoResponse[] = await options.client().tools.results({
      sessionId,
      parent_message_id: messageId,
    });

    const allToolCount = toolInfoList.length
    const doneToolCount = toolInfoList.reduce(
      (count, toolInfo) => count + (toolInfo.status !== "pending" ? 1 : 0),
      0,
    );
    if (allToolCount < 1 || allToolCount > doneToolCount) {
      return
    }

    const toolMessages = toolInfoList
      .filter((toolInfo) => toolInfo.status !== "pending")
      .map((toolInfo) => ({
        id: toolInfo.tool_call_id,
        parent_message_id: toolInfo.parent_message_id,
        role: MessageRoles.TOOL,
        status: MessageStatus.TOOL_CALLED,
        content: toolInfo.content,
        tool_call_id: toolInfo.tool_call_id,
      }));

    options.chatExecutor.enqueue({
      session_id: sessionId,
      workspace_id: options.workspaceId(),
      session_title: options.sessionTitle(),
      provider,
      model,
      thinking_level,
      content: "",
      parent_message_id: messageId,
      messages: toolMessages,
    });
  }

  const runTool = async (
    message: LocalChatMessage,
    toolId: string,
    approved: boolean,
  ) => {
    const sessionId = options.sessionId();
    if (!sessionId) return;

    const response = await options.client().tools.approve({
      sessionId,
      toolId,
      body: {approved: approved},
    });

    options.chatExecutor.saveToolResult(
      message.session_id ?? "",
      message.id ?? "",
      response,
    );

  };

  const resolve = async (
    message: LocalChatMessage,
    toolId: string,
    approved: boolean,
    provider: string,
    model: string,
    thinking_level?: string | null
  ) => {
   await runTool(message, toolId, approved);
   await submitAllTollDoneMsg(message.session_id ?? "", message.id ?? "", provider, model, thinking_level);
  }

  const autoExecute = async (
    message: LocalChatMessage,
    permission: "read" | "edit" | "full",
    provider: string,
    model: string,
    thinking_level?: string | null,
  ) => {
    const key = messageKey(message);

    const waiting_execute_remote_calls = findWaitingExecuteToolCalls(message);
    debugger
    for (const call of waiting_execute_remote_calls) {
      const toolId = String(call.id ?? "");
      if (!toolId) continue;
      if (attempted.has(`${key}:${toolId}`)) continue;

      const dangerous = Boolean(
        (call.arguments as Record<string, unknown> | undefined)?.dangerous,
      );
      if (permission === "edit" && dangerous) continue;

      attempted.add(`${key}:${toolId}`);
      await runTool(message, toolId, true);
    }

    if (waiting_execute_remote_calls && waiting_execute_remote_calls.length > 0){
      for (const call of waiting_execute_remote_calls) {
        const toolId = String(call.id ?? "");
        if (attempted.has(`${key}:${toolId}`)) continue;

        const dangerous = Boolean(
          (call.arguments as Record<string, unknown> | undefined)?.dangerous,
        );
        if (permission === "edit" && dangerous) return;

        await submitAllTollDoneMsg(message.session_id ?? "", message.id ?? "", provider, model, thinking_level);
      }

    }
  };

  const retry = async (
    message: LocalChatMessage,
    permission: "read" | "edit" | "full",
    provider: string,
    model: string,
    thinking_level?: string | null,
  ) => {
    const waiting_execute_remote_calls = findWaitingExecuteToolCalls(message);
    if(waiting_execute_remote_calls && waiting_execute_remote_calls.length > 0){
      await autoExecute(message, permission, provider, model, thinking_level);
    } else {
      if (!message.session_id) {
        return
      }

      const {tenant_id, user_id} = options.identity();
      const request: AddMessageRequest = {
        tenant_id,
        user_id,
        workspace_id: options.workspaceId(),
        session_id: options.sessionId(),
        session_title: options.sessionTitle(),
        tools:[],
        messages:[],
        parent_message_id: message.id ?? null,
        llm: {provider: provider, model: model, thinking_level: thinking_level},
      };

      void options.chatExecutor.start()
      await options.client()?.events.retry({sessionId: options.sessionId(), body: request})
    }
  };

  return {resolve, autoExecute, retry};
}
