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

export interface ToolExecution {
  /** 记录一个工具的审批结果；同一消息的所有工具都处理完后提交云端。 */
  tool_approval: (
    toolId: string,
    approved: boolean,
    provider: string,
    model: string,
    thinking_level?: string | null
  ) => Promise<void>;
}

/** 用户审批后执行工具，并把 assistant + tool 消息重新提交给云端继续 Loop。 */
export function createToolExecutionLoop(options: ToolExecutionLoopOptions): ToolExecution {

  const tool_approval = async (
    toolId: string,
    approved: boolean,
    provider: string,
    model: string,
    thinking_level?: string | null
  ) => {

    const sessionId = options.sessionId();
    if (!sessionId) return;

    await options.client().tools.approve({
      sessionId,
      toolId,
      body: {
        approved: approved,
        llm: {
          provider: provider,
          model: model,
          thinking_level: thinking_level,
        }
      },
    });
  }

  return {tool_approval};
}
