/** 消息（cloud `/api/messages`）相关类型。 */
import {ToolApprovalStatus, ToolRunStatus} from "./common.types";

export type ToolLocation = "local" | "remote";

/** 工具调用定义。 */
export interface ToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  location: ToolLocation;
}

export interface ToolTask {
  id?: number | null;
  tool_id: string;
  parent_message_id?: string | null;
  session_id?: string;
  tool_name?: string;
  request_data?: Record<string, unknown> | null;
  summary?: string | null;
  risk_reason?: string | null;
  approval_status?: string | null;
  run_status?: string | null;
  result_content?: string | null;
  tool_call_status?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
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
  approval_status?: string | null;
  run_status?: string | null;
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
  thinking_messages?: MessageResponse[] | null;
  stop_flag?: boolean | null;
  approval_status?: ToolApprovalStatus | null;
  run_status?: ToolRunStatus | null;
  tool_tasks?: ToolTask[] | null;
}

export interface MessageListRequest {
  session_id: string;
  page?: number;
  page_size?: number;
}

export interface MessageListTreeRequest {
  sessionId: string;
  query?: {
    page?: number;
    page_size?: number;
  };
}

export interface MessagePageResponse {
  total: number | null;
  page: number | null;
  page_size: number | null;
  rows: MessageResponse[];
  /** 当前页消息的子消息（工具结果、thinking_end 等）。 */
  child?: MessageResponse[] | null;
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

    USER = "user",

    START = "start",

    MESSAGE_START = "message.start",
    MESSAGE_DELTA = "message.delta",
    MESSAGE_END = "message.end",

    THINKING_START = "thinking.start",
    THINKING_ITEM_START = "thinking.item.start",
    THINKING_ITEM_DELTA = "thinking.item.delta",
    THINKING_ITEM_END = "thinking.item.end", //return content is \n
    THINKING_END = "thinking.end", // return completed thinking content

    TOOL_CALLING = "tool_calling",  // return completed tool data
    TOOL_WAITING_APPROVED = "tool_waiting_approved",
    TOOL_RUNNING = "tool_running",
    TOOL_CALLED = "tool_called",

    STOP = "stop", // return usage data
    ALL_MESSAGES = "all_messages",  // return all message, not include usage data

    ERROR = "error",
    DONE = "done",
}
