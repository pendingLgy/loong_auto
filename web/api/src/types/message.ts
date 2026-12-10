/** 消息（cloud `/api/messages`）相关类型。 */

export type ToolLocation = "local" | "remote";

/** 工具调用定义。 */
export interface ToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  location: ToolLocation;
  executed: boolean;
}

/** 工具结果消息。 */
export interface ToolCallMessage {
  id: string | null;
  message_id?: string | null;
  parent_message_id?: string | null;
  role: string;
  status: string | null;
  content: string;
  tool_call_id: string | null;
  created?: string | number | null;
}

export interface MessageResponse {
  id: string;
  tenant_id: string;
  user_id: string;
  session_id: string;
  model: string | null;
  message_id: string | null;
  parent_message_id: string | null;
  created: string | null;
  role: string | null;
  content: string | null;
  status: string | null;
  finish_reason: string | null;
  tool_calls: ToolCall[] | null;
  tool_call_messages: ToolCallMessage[] | null;
  remote_tool_calls: ToolCall[] | null;
  tool_call_id: string | null;
}

export interface MessageListRequest {
  session_id: string;
  page?: number;
  page_size?: number;
}

export interface MessagePageResponse {
  total: number | null;
  page: number | null;
  page_size: number | null;
  rows: MessageResponse[];
  /** 当前页消息的子消息（工具结果、thinking_end 等）。 */
  child?: MessageResponse[] | null;
}

/** 云端原始消息字段。 */
export interface RawMessageResponse {
  id?: unknown;
  tenant_id?: unknown;
  user_id?: unknown;
  session_id?: unknown;
  model?: unknown;
  message_id?: unknown;
  parent_message_id?: unknown;
  created?: unknown;
  role?: unknown;
  content?: unknown;
  status?: unknown;
  finish_reason?: unknown;
  tool_calls?: unknown;
  tool_call_messages?: unknown;
  remote_tool_calls?: unknown;
  tool_call_id?: unknown;
}

export enum MessageRoles {
    SYSTEM = "system",
    USER = "user",
    ASSISTANT = "assistant",
    TOOL = "tool",
}

export enum MessageStatus {
    CONNECTED = "connected",
    HEARTBEAT = "heartbeat",

    START = "start",
    RUNNING = "running",
    TOOL_CALLING = "tool_calling",
    TOOL_CALLED = "tool_called",
    STOP = "stop",
    THINKING = "thinking",
    THINKING_END = "thinking_end",
    ALL_MESSAGES = "all_messages",
}

