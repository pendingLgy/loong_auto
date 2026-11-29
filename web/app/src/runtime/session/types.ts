import type {ApiClient} from "../http";

/** 本地聊天消息。 */
export interface LocalChatMessage {
  id: string;
  sessionId: string;
  role: string;
  content: string;
  status: string;
  history: boolean;
  createdAt: string;
}

/** 待发送消息。 */
export interface PendingChatMessage {
  messageId: string;
  sessionId: string;
  workspaceId: string;
  sessionTitle: string;
  provider: string;
  model: string;
  content: string;
}

/** 入队参数。 */
export interface EnqueueChatMessage {
  sessionId: string;
  workspaceId: string;
  sessionTitle: string;
  provider: string;
  model: string;
  content: string;
}

/** SSE 事件中的消息。 */
export interface LoopChatMessage {
  id?: string;
  role?: string;
  content?: string;
  status?: string;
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
  tenantId: string;
  userId: string;
}

export interface ChatExecutorOptions {
  apiClient: () => ApiClient;
  serverUrl: () => string;
  headers?: () => HeadersInit;
  identity: () => ChatIdentity;
  storage?: Storage;
  onError?: (message: string) => void;
  onChange?: () => void;
}

export interface ChatExecutor {
  enqueue: (message: EnqueueChatMessage) => void;
  start: () => void;
  stop: () => void;
  isStreaming: () => boolean;
  pendingCount: () => number;
  messages: (sessionId: string) => LocalChatMessage[];
}
