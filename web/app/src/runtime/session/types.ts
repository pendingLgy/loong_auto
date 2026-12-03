import type {ApiClient} from "../http";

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
  tool_calls: Array<Record<string, unknown>> | null;
  tool_call_messages?: Array<Record<string, unknown>> | null;
  remote_tool_calls?: Array<Record<string, unknown>> | null;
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
  content: string;
}

/** 入队参数。 */
export interface EnqueueChatMessage {
  session_id: string;
  workspace_id: string;
  session_title: string;
  provider: string;
  model: string;
  content: string;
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
  tool_calls?: Array<Record<string, unknown>>;
  tool_call_id?: string;
  [key: string]: unknown;
}

/** SSE 循环事件。 */
export interface LoopEvent {
  client_id?: string;
  session_id?: string;
  error?: boolean;
  last_message_event?: string;
  messages?: LoopChatMessage[];
  tool_call_messages?: LoopChatMessage[];
  tool_calls?: unknown[];
  remote_tool_calls?: unknown[];
  [key: string]: unknown;
}

export interface ChatIdentity {
  tenant_id: string;
  user_id: string;
}

export interface ChatExecutorOptions {
  apiClient: () => ApiClient;
  serverUrl: () => string;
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
  saveToolResult: (sessionId: string, parentMessageId: string, result: {
    id: string | null;
    role: string;
    status: string | null;
    content: string;
    tool_call_id: string | null;
  }) => void;
  remove_session:(sessionId: string) => void;
  clearAll: () => void;
  subscribe: (sessionId: string, listener: () => void) => () => void;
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
    TOOL_APPROVAL_REQUIRED = "tool_approval_required",
    TOOL_CALLED = "tool_called",
    STOP = "stop",
    ALL_MESSAGES = "all_messages",
}
