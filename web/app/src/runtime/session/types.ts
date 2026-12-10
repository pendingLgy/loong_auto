import type {ApiClient} from "../http";
import {AddMessageRequest, ToolCall, ToolInfoResponse} from "@loong/web-api";


/** 本地聊天消息。 */
export interface LocalChatMessage {
  id: string | null;
  message_id?: string | null;
  parent_message_id?: string | null;
  chunk_id?: string | null;
  session_id: string;
  model: string | null;
  created: number | null;
  role: string;
  finish_reason: string | null;
  status: string;
  content: string;
  /** thinking_end 合并出的推理内容。 */
  reasoning?: string | null;
  /** thinking 子消息，按 created 与工具一起展示。 */
  thinking_messages?: LocalChatMessage[] | null;
  tool_calls: ToolCall[] | null;
  tool_call_messages?: LocalChatMessage[] | null;
  remote_tool_calls?: ToolCall[] | null;
  tool_call_id: string | null;
  history: boolean;
  streaming: boolean;
}

/** 待发送消息。 */
export interface PendingChatMessage {
  message_id: string;
  session_id: string;
  workspace_id: string;
  session_title: string;
  provider: string;
  model: string;
  thinking_level?: string | null;
  content: string;
  parent_message_id?: string | null;
  /** 工具续跑等场景直接提交的完整消息，不再追加用户消息。 */
  messages?: AddMessageRequest["messages"];
}

/** 入队参数。 */
export interface EnqueueChatMessage {
  session_id: string;
  workspace_id: string;
  session_title: string;
  provider: string;
  model: string;
  thinking_level?: string | null;
  content: string;
  parent_message_id?: string | null;
  /** 工具续跑等场景直接提交的完整消息，不再追加用户消息。 */
  messages?: AddMessageRequest["messages"];
}

/** SSE 事件中的消息。 */
export interface LoopChatMessage {
  id?: string;
  parent_message_id?: string;
  model?: string;
  created?: number;
  role?: string;
  raw?: Record<string, unknown>;
  finish_reason?: string;
  status?: string;
  input_tokens?: number;
  output_tokens?: number;
  total_tokens?: number;
  content?: string;
  tool_calls?: ToolCall[];
  tool_call_id?: string;
}

/** SSE 循环事件。 */
export interface LoopEvent {
  client_id?: string;
  session_id?: string;
  error?: boolean;
  last_message_event?: string;
  messages?: LoopChatMessage[];
  tool_call_messages?: LoopChatMessage[];
  tool_calls?: ToolCall[];
  remote_tool_calls?: ToolCall[];
}

export interface ChatIdentity {
  tenant_id: string;
  user_id: string;
}

export interface ChatExecutorOptions {
  apiClient: () => ApiClient;
  headers?: () => HeadersInit;
  identity: () => ChatIdentity;
  onError?: (message: string) => void;
}

export interface ChatExecutor {
  enqueue: (message: EnqueueChatMessage) => void;
  new_chat: (message: EnqueueChatMessage) => Promise<boolean>;
  start: () => void;
  stop: () => void;
  pendingCount: () => number;
  messages: (sessionId: string) => LocalChatMessage[];
  saveToolResult: (sessionId: string, parentMessageId: string, result: ToolInfoResponse) => void;
  remove_session:(sessionId: string) => void;
  clearAll: () => void;
  subscribe: (sessionId: string, listener: () => void) => () => void;
}

