import {
  AddMessageRequest, HttpRequestError,
  MessageRoles,
  MessageStatus,
  ToolCall,
} from "@loong/web-api";
import {createSseEventConnection, type SseEvent, type SseEventConnection} from "./sse";
import {type ChatStorage, createChatStorage} from "./storage";
import {
  EnqueueChatMessage,
  LocalChatMessage,
  LoopChatMessage,
  LoopEvent,
  PendingChatMessage, RetrySubmitMessage,
} from "./types";
import {
  mergeToolCallsByKey,
  mergeToolMessageArray,
  newId,
  toLocalToolResult
} from "./sse-message-util";
import {ServerApiClient} from "../http/http-executor";
import {TokenManager} from "../http/refresh-token";
import {toErrorMessage} from "../http/http-client";

const RECONNECT_MS = 1_000;
const SSE_MAX_RECONNECT_ATTEMPTS = 5;
const SSE_CHECK_INTERVAL_MS = 5_000;
const SSE_RESPONSE_TIMEOUT_MS = 20_000;
const COMPENSATION_MS = 3_000;
const CONNECT_TIMEOUT_MS = 5_000;
const MAX_SUBMIT_ATTEMPTS = 3;

const errorMessage = (reason: unknown) =>
  reason instanceof Error ? reason.message : String(reason);


export interface ChatIdentity {
  tenant_id: string;
  user_id: string;
}

export interface ChatExecutorOptions {
  apiClient: () => ServerApiClient;
  headers?: () => HeadersInit;
  tokenManager: TokenManager;
  onSessionExpired: () => void;
  identity: () => ChatIdentity;
  onError?: (message: string) => void;
  onConnectionError?: (attempt: number, maxAttempts: number) => void;
  onConnectionFailed?: (maxAttempts: number) => void;
  onServerError?: (message: string) => void;
  onConnected?: () => void;
}

export interface ChatExecutor {
  initLastPageMessages: (session_id: string, messages: LocalChatMessage[]) => void;
  enqueue: (message: EnqueueChatMessage) => void;
  new_chat: (message: EnqueueChatMessage) => Promise<string | undefined>;
  start: () => void;
  stop: () => void;
  pendingCount: () => number;
  messages: (sessionId: string) => LocalChatMessage[];
  remove_session: (sessionId: string) => void;
  clearAll: () => void;
  subscribe: (sessionId: string, listener: () => void) => () => void;
  doRetrySubmitMessage: (retryMessage:RetrySubmitMessage) => Promise<void>;
}

interface Connection {
  sse: SseEventConnection;
  connected: boolean;
  lastEventAt: number;
  handshakeTimer?: ReturnType<typeof setTimeout>;
  healthTimer?: ReturnType<typeof setInterval>;
}

/** 创建聊天消息队列与 SSE 处理 pipeline。 */
export function createChatExecutor(options: ChatExecutorOptions): ChatExecutor {
  const storage: ChatStorage = createChatStorage(window.localStorage);

  const queues = new Map<string, PendingChatMessage>();
  const busySessions = new Set<string>();
  const messages = new Map<string, LocalChatMessage[]>();
  const parentStreams = new Map<string, string>();
  const listeners = new Map<string, () => void>();
  let connection: Connection | undefined;
  let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
  let compensationTimer: ReturnType<typeof setInterval> | undefined;
  let stopped = false;
  let reconnectAttempts = 0;
  let retryExhausted = false;
  const attempts = new Map<string, number>();


  const publish_listener = (sessionId: string) => {
    try {
      if (listeners.get(sessionId)) {
        const targetListener = listeners.get(sessionId)
        if (targetListener) {
          targetListener();
        }
      }
    } catch (e) {
      console.error(e)
    }
  };

  const report = (reason: unknown) => options.onError?.(errorMessage(reason));

  const getMessages = (sessionId: string): LocalChatMessage[] => {
    let current = messages.get(sessionId);
    if (!current) {
      current = storage.loadMessages(sessionId);
      messages.set(sessionId, current);
    }
    return current;
  };

  const saveMessages = (sessionId: string) => {
    storage.saveMessages(sessionId, getMessages(sessionId));
  };

  const persistQueue = () => {
    storage.saveQueue([...queues.values()]);
  };

  const appendUserMessage = (pending: PendingChatMessage) => {
    if (pending.messages?.length) return;
    const list = getMessages(pending.session_id);
    list.push({
      id: pending.message_id,
      message_id: pending.message_id,
      session_id: pending.session_id,
      model: pending.model,
      created: Math.floor(Date.now() / 1000),
      role: MessageRoles.USER,
      finish_reason: null,
      status: MessageStatus.USER,
      content: pending.content,
      tool_calls: null,
      tool_call_id: null,
      history: false,
      streaming: false,
    });
    saveMessages(pending.session_id);
  };


  const clearHandshakeTimer = (current: Connection) => {
    if (current.handshakeTimer) {
      clearTimeout(current.handshakeTimer);
      current.handshakeTimer = undefined;
    }
  };

  const clearHealthCheck = (current: Connection) => {
    if (current.healthTimer) {
      clearInterval(current.healthTimer);
      current.healthTimer = undefined;
    }
  };

  const submitPending = async (pending: PendingChatMessage) => {
    try {
      const {tenant_id, user_id} = options.identity();
      const request: AddMessageRequest = {
        tenant_id,
        user_id,
        workspace_id: pending.workspace_id,
        session_id: pending.session_id,
        parent_message_id: pending.parent_message_id ?? null,
        session_title: pending.session_title,
        llm: {
          provider: pending.provider,
          model: pending.model,
          thinking_level: pending.thinking_level
        },
        tools: [],
        messages: pending.messages?.length ? pending.messages : [{
          id: pending.message_id,
          model: pending.model,
          // created: Date.now(),
          role: MessageRoles.USER,
          raw: null,
          finish_reason: null,
          status: MessageStatus.USER,
          input_tokens: 0,
          output_tokens: 0,
          total_tokens: 0,
          content: pending.content,
          tool_calls: null,
          tool_call_id: null,
        }],
      };
      await options.apiClient().events.submit({
        sessionId: pending.session_id,
        body: request,
      });

      // remark tool message is submit
      if(request.messages[0].role === MessageRoles.TOOL){
        const list = getMessages(pending.session_id)
        const parent_msg = list.find((item) => item.id === request.parent_message_id);
        if (!parent_msg) {
          console.error("Not find parent message.", pending);
        } else {
          parent_msg.tool_all_submit_flag = true
          saveMessages(pending.session_id)
        }
      }

      queues.delete(pending.message_id);
      attempts.delete(pending.message_id);
      busySessions.delete(pending.session_id);
      persistQueue();
    } catch (reason) {
      const count = (attempts.get(pending.message_id) ?? 0) + 1;
      attempts.set(pending.message_id, count);
      if (count >= MAX_SUBMIT_ATTEMPTS) {
        queues.delete(pending.message_id);
        attempts.delete(pending.message_id);

        const chat_msg: LoopChatMessage = {
          id: newId(""),
          model: pending.model,
          created: Math.floor(Date.now() / 1000),
          role: MessageRoles.ASSISTANT,
          status: MessageStatus.ERROR,
          content: errorMessage(reason),
        }

        const payload: LoopEvent = {
          session_id: pending.session_id,
          error: true,
          last_message_event: MessageStatus.ERROR,
          messages: [chat_msg]
        }

        appendErrorEvent(payload)
        publish_listener(pending.session_id)
      }

      persistQueue();
      busySessions.delete(pending.session_id);
      report(reason);

      if (connection && connection?.connected) void drain();
      else connect()
    }
  };

  const loading_queue = () => {
    if (!storage.loadQueue() || storage.loadQueue().length < 1) {
      return
    }

    for (const item of storage.loadQueue()) {
      queues.set(item.message_id, item)
    }
  }

  const drain = async () => {
    loading_queue()
    const next = queues.values().next().value;
    if (!next) return;
    if (busySessions.has(next.session_id)) return;

    busySessions.add(next.session_id);
    await submitPending(next);
  };

  const connect = () => {
    if (connection) {
      drain()
      return;
    }
    if (stopped || retryExhausted) return;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = undefined;
    }

    const url = `/api/cloud/sse/subscribe`;

    const current: Connection = {
      sse: {close: () => undefined, closed: () => false},
      connected: false,
      lastEventAt: Date.now(),
    };

    const headers = new Headers(options.headers?.());

    current.handshakeTimer = setTimeout(() => {
      if (connection === current && !current.connected) current.sse.close();
    }, CONNECT_TIMEOUT_MS);

    current.sse = createSseEventConnection({
      url: url,
      headers: headers,
      tokenManager: options.tokenManager,
      onSessionExpired: options.onSessionExpired,
      onOpen: () => {
        clearHandshakeTimer(current);
        current.connected = true;
        current.lastEventAt = Date.now();
        reconnectAttempts = 0;
        retryExhausted = false;
        options.onConnected?.();
        void drain();
      },
      onEvent: (event) => {
        current.lastEventAt = Date.now();
        handleEvent(current, event);
      },
      onError: (reason) => report(reason),
      onClose: () => {
        clearHealthCheck(current);
        if (connection !== current) return;
        clearHandshakeTimer(current);
        current.connected = false;
        connection = undefined;
        if (stopped) return;
        reconnectAttempts += 1;
        if (reconnectAttempts > SSE_MAX_RECONNECT_ATTEMPTS) {
          retryExhausted = true;
          options.onConnectionFailed?.(SSE_MAX_RECONNECT_ATTEMPTS);
          return;
        }
        options.onConnectionError?.(reconnectAttempts, SSE_MAX_RECONNECT_ATTEMPTS);
        reconnectTimer = setTimeout(() => {
          reconnectTimer = undefined;
          connect();
        }, RECONNECT_MS);
      },
    });

    current.healthTimer = setInterval(() => {
      if (connection !== current) return;
      if (Date.now() - current.lastEventAt <= SSE_RESPONSE_TIMEOUT_MS) return;
      clearHealthCheck(current);
      current.sse.close();
    }, SSE_CHECK_INTERVAL_MS);
    connection = current;
  };

  const appendErrorEvent = (payload: LoopEvent) => {
    if (!Array.isArray(payload.messages)) return;
    if (!payload.session_id) return;

    const sessionId = payload.session_id;
    const message: LoopChatMessage = payload.messages[0]
    const list = getMessages(sessionId);

    list.push({
      id: message.id,
      message_id: message.id,
      parent_message_id: message.parent_message_id,
      session_id: sessionId,
      model: message.model ?? null,
      created: message.created ?? Math.floor(Date.now() / 1000),
      status: MessageStatus.ERROR,
      role: MessageRoles.ASSISTANT,
      content: message.content ?? "",
      history: false,
      streaming: false,
    });

    saveMessages(sessionId);
  }

  const appendThinkingEvent = (payload: LoopEvent) => {
    if (!Array.isArray(payload.messages)) return;
    if (!payload.session_id) return;

    const sessionId = payload.session_id;
    const type = payload.last_message_event;
    const message: LoopChatMessage = payload.messages[0]

    const list = getMessages(sessionId);
    // must be have parent_message_id
    const parent_msg = list.find((item) =>
      item.id === message.parent_message_id || item.message_id === message.parent_message_id);
    if (!parent_msg) {
      console.error("Not find parent message. thinking_id:" + message.id)
      return;
    }

    const end_flag = type === MessageStatus.THINKING_END

    const fields = {
      model: message.model ?? null,
      created: message.created ?? Math.floor(Date.now() / 1000),
      finish_reason: message.finish_reason ?? null,
      status: type,
      tool_calls: message.tool_calls ?? null,
      tool_call_id: message.tool_call_id ?? null,
      history: end_flag,
      streaming: !end_flag,
    }

    const content = message.content ?? "";
    const thinkingMessages = [...(parent_msg.thinking_messages ?? [])];
    const existing = thinkingMessages.find((item) => item.id === message.id || item.message_id === message.id);
    if (existing) {
      existing.content = end_flag ? content : existing.content + content;
      Object.assign(existing, fields);
    } else {
      thinkingMessages.push({
        id: message.id,
        message_id: message.id,
        parent_message_id: message.parent_message_id ?? null,
        session_id: sessionId,
        ...fields,
        role: MessageRoles.ASSISTANT,
        content,
      } as LocalChatMessage);
    }
    parent_msg.thinking_messages = thinkingMessages;
    parent_msg.reasoning = thinkingMessages
      .map((item) => item.content)
      .filter((value): value is string => Boolean(value && value.trim()))
      .join("\n");

    saveMessages(sessionId);
  }

  const appendMessageEvent = (payload: LoopEvent) => {
    if (!Array.isArray(payload.messages)) return;
    if (!payload.session_id) return;

    const sessionId = payload.session_id;
    const type = payload.last_message_event;
    const message: LoopChatMessage = payload.messages[0]
    const end_flag = type === MessageStatus.MESSAGE_END

    const fields = {
      model: message.model ?? null,
      created: message.created ?? Math.floor(Date.now() / 1000),
      finish_reason: message.finish_reason ?? null,
      status: type,
      tool_calls: message.tool_calls ?? null,
      tool_call_id: message.tool_call_id ?? null,
      history: end_flag,
      streaming: !end_flag,
    }

    const content = message.content ?? "";

    const list = getMessages(sessionId);

    if (message.parent_message_id){
      const parent_msg = list.find((item) => item.id === message.parent_message_id);
      if (!parent_msg) {
        console.error("Not find parent message.", {
          message_id: message.id,
          payload,
        });
        return;
      }

      if (type == MessageStatus.MESSAGE_START) {
        parent_msg.content = ""
      }
      parent_msg.content = end_flag ? content : parent_msg.content + content;

    } else {
      const existing = list.find((item) => item.id === message.id);

      if (existing) {
        if (type == MessageStatus.MESSAGE_START) {
          existing.content = ""
        }

        existing.content = end_flag ? content : existing.content + content;
        Object.assign(existing, fields);
      } else {
        list.push({
          id: message.id,
          message_id: message.id,
          parent_message_id: message.parent_message_id ?? null,
          session_id: sessionId,
          ...fields,
          role: MessageRoles.ASSISTANT,
          content,
        } as LocalChatMessage);
      }
    }

    saveMessages(sessionId);
  }

  const appendToolCallingEvent = (payload: LoopEvent) => {
    if (!Array.isArray(payload.messages)) return;
    if (!payload.session_id) return;

    const sessionId = payload.session_id;
    const message: LoopChatMessage = payload.messages[0]
    const toolCalls = (message.tool_calls ?? payload.tool_calls ?? null) as ToolCall[] | null;
    const remoteToolCalls = (payload.remote_tool_calls ?? null) as ToolCall[] | null;
    const toolCallMessages = (payload.tool_call_messages ?? null) as LocalChatMessage[] | null;

    const fields = {
      message_id: message.id,
      session_id: payload.session_id,
      role: message.role,
      parent_message_id: message.parent_message_id ?? null,
      model: message.model ?? null,
      created: message.created ?? Math.floor(Date.now() / 1000),
      finish_reason: message.finish_reason ?? "",
      status: message.status ?? MessageStatus.TOOL_CALLING,
      content: message.content ?? "",
      tool_calls: toolCalls,
      tool_call_messages: toolCallMessages,
      remote_tool_calls: remoteToolCalls,
      tool_call_id: message.tool_call_id ?? null,
      history: true,
      streaming: false,
    } as LocalChatMessage;

    const list = getMessages(sessionId);
    const parent_msg = message.parent_message_id
      ? list.find((item) => item.message_id === message.parent_message_id) : undefined;

    const existing = list.find((item) => item.message_id === message.id);

    if (parent_msg && parent_msg !== existing) {
      parent_msg.tool_calls = mergeToolCallsByKey(parent_msg.tool_calls, toolCalls);
      parent_msg.remote_tool_calls = mergeToolCallsByKey(parent_msg.remote_tool_calls, remoteToolCalls);
      parent_msg.tool_call_messages = mergeToolMessageArray(parent_msg.tool_call_messages, toolCallMessages);
      if (existing) {
        const index = list.indexOf(existing);
        if (index >= 0) list.splice(index, 1);
      }
    } else if (existing) {
      Object.assign(existing, fields);
    } else {
      list.push(fields);
    }

    saveMessages(sessionId);
  }

  const appendToolCalledEvent = (payload: LoopEvent) => {
    if (!Array.isArray(payload.messages)) return;
    if (!payload.session_id) return;

    const sessionId = payload.session_id;
    const message: LoopChatMessage = payload.messages[0]
    const type = payload.last_message_event;

    const list = getMessages(sessionId);
    // must be have parent_message_id
    const parent_msg = list.find((item) =>
      item.message_id === message.parent_message_id);
    if (!parent_msg) {
      console.error("Not find parent message. tool_called_id:" + message.id)
      return;
    }

    const fields = {
      model: message.model ?? null,
      created: message.created ?? Math.floor(Date.now() / 1000),
      status: type,
      history: true,
      streaming: false,
      tool_call_id: message.tool_call_id,
      run_status: message.run_status ?? null,
      approval_status: message.approval_status ?? null,
    }
    const content = message.content ?? "";

    const newToolCalled: LocalChatMessage = {
      id: message.id,
      message_id: message.id,
      parent_message_id: message.parent_message_id ?? null,
      session_id: sessionId,
      ...fields,
      role: MessageRoles.TOOL,
      content,
    } as LocalChatMessage

    const toolCallMessage = toLocalToolResult(newToolCalled)
    const results = [...(parent_msg.tool_call_messages ?? [])];
    const index = results.findIndex((item) =>
      (item.id === message.id)
      || (toolCallMessage.tool_call_id && String(item.tool_call_id ?? "") === String(toolCallMessage.tool_call_id)));

    if (index >= 0) results[index] = { ...results[index], ...toolCallMessage };
    else results.push(toolCallMessage);

    parent_msg.tool_call_messages = results;

    saveMessages(sessionId);

  }

  const appendStopMessage = (payload: LoopEvent) => {
    if (!Array.isArray(payload.messages)) return;
    if (!payload.session_id) return;

    const type = payload.last_message_event;
    const sessionId = payload.session_id;
    const message: LoopChatMessage = payload.messages[0]

    const list = getMessages(sessionId);

    if (message.parent_message_id){
      const parent_msg = list.find((item) => item.id === message.parent_message_id);
      if (!parent_msg) {
        console.error("Not find parent message.", {
          message_id: message.id,
          payload,
        });
        return;
      }
      parent_msg.stop_flag = true
    } else {
      const existing = list.find((item) => item.message_id === message.id);
      if (!existing) {
        console.error("Not find message.", {
          message_id: message.id,
          payload,
        });
        return;
      }

      existing.stop_flag = true
    }

    saveMessages(sessionId)
  }

  const appendErrorMessage = (payload: LoopEvent) => {
    if (!Array.isArray(payload.messages)) return;
    if (!payload.session_id) return;

    const type = payload.last_message_event;
    const sessionId = payload.session_id;
    const message: LoopChatMessage = payload.messages[0]

    const list = getMessages(sessionId);

    if (message.parent_message_id) {
      const parent_msg = list.find((item) => item.id === message.parent_message_id);
      if (!parent_msg) {
        console.error("Not find parent message.", {
          message_id: message.id,
          payload,
        });
        return;
      }
      parent_msg.content = parent_msg.content + message.content
      parent_msg.stop_flag = true
    } else {
      const existing = list.find((item) => item.message_id === message.id);
      if (existing) {
        if (existing.content && existing.content.length > 0) {
          existing.content = existing.content + "\n" + message.content;
        } else {
          existing.content = message.content ?? "";
        }
        existing.stop_flag = true
      } else {
        list.push({
          id: message.id,
          message_id: message.id,
          parent_message_id: message.parent_message_id ?? null,
          session_id: sessionId,
          role: MessageRoles.ASSISTANT,
          content: message.content,
          model: message.model ?? null,
          created: message.created ?? Math.floor(Date.now() / 1000),
          finish_reason: message.finish_reason ?? null,
          status: type,
          tool_calls: null,
          tool_call_id: null,
          history: true,
          streaming: false,
          stop_flag: true,
        } as LocalChatMessage);
      }
    }

    saveMessages(sessionId)
  }

  const handleEvent = (current: Connection, event: SseEvent) => {
    if (connection !== current) return;
    let payload: LoopEvent;
    try {
      payload = JSON.parse(event.data) as LoopEvent;
    } catch {
      return;
    }

    const type = payload.last_message_event;

    if (type === MessageStatus.CONNECTED) {
      clearHandshakeTimer(current);
      current.connected = true;
    }

    // end event
    if (type === MessageStatus.ALL_MESSAGES || type === MessageStatus.DONE){
      return
    }
    else if (type === MessageStatus.STOP) {
      appendStopMessage(payload)
      if (payload.session_id) {
        publish_listener(payload.session_id)
      }
      return;
    } else if (type === MessageStatus.ERROR) {
      if (payload.session_id && payload.messages?.length) {
        appendErrorMessage(payload)
        publish_listener(payload.session_id)
      } else {
        const message = payload.messages?.[0]?.content?.trim();
        options.onServerError?.(message || "服务端异常");
      }
      return;
    }

    const sessionId = payload.session_id;
    if (!type || !sessionId || type === MessageStatus.ALL_MESSAGES) {
      return;
    }

    try {

      // receive empty content message
      if (type === MessageStatus.START) {
        appendMessageEvent(payload)

      } else if (type === MessageStatus.THINKING_START
        || type === MessageStatus.THINKING_ITEM_START
        || type === MessageStatus.THINKING_ITEM_DELTA
        || type === MessageStatus.THINKING_ITEM_END
        || type === MessageStatus.THINKING_END
      ) {
        appendThinkingEvent(payload)

      } else if (type === MessageStatus.MESSAGE_START
        || type === MessageStatus.MESSAGE_DELTA
        || type === MessageStatus.MESSAGE_END
      ) {
        appendMessageEvent(payload)

      } else if (type === MessageStatus.TOOL_CALLING) {
        appendToolCallingEvent(payload)
      } else if (type === MessageStatus.TOOL_WAITING_APPROVED
        || type === MessageStatus.TOOL_RUNNING
        || type === MessageStatus.TOOL_CALLED
      ) {
        appendToolCalledEvent(payload)
      }
    } catch (e) {
      console.error(e)
    } finally {
      publish_listener(sessionId)
    }

  };

  const start = () => {
    stopped = false;
    retryExhausted = false;
    reconnectAttempts = 0;
    connect();
  };

  const stop = () => {
    stopped = true;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = undefined;
    }
    if (compensationTimer) {
      clearInterval(compensationTimer);
      compensationTimer = undefined;
    }
    if (connection) {
      const current = connection;
      connection = undefined;
      clearHandshakeTimer(current);
      clearHealthCheck(current);
      current.sse.close();
    }
  };

  const enqueue = (message: EnqueueChatMessage) => {
    const pending: PendingChatMessage = {
      message_id: newId(null),
      session_id: message.session_id,
      workspace_id: message.workspace_id,
      session_title: message.session_title,
      provider: message.provider,
      model: message.model,
      thinking_level: message.thinking_level,
      content: message.content,
      parent_message_id: message.parent_message_id,
      messages: message.messages,
    };
    appendUserMessage(pending);
    publish_listener(pending.session_id)
    queues.set(pending.message_id, pending);
    persistQueue();
    start();
  }

  const new_chat = async (message: EnqueueChatMessage):Promise<string | undefined> => {
    try {
      const pending: PendingChatMessage = {
        message_id: newId(null),
        session_id: message.session_id,
        workspace_id: message.workspace_id,
        session_title: message.session_title,
        provider: message.provider,
        model: message.model,
        thinking_level: message.thinking_level,
        content: message.content,
        parent_message_id: message.parent_message_id,
        messages: message.messages,
      };
      appendUserMessage(pending);
      queues.set(pending.message_id, pending);
      persistQueue();

    } catch (e) {
      console.error("new chat error",e)
      return toErrorMessage(e)
    }
  }

  const initLastPageMessages = (session_id:string, messages: LocalChatMessage[]) => {
    const sortMessages = messages.sort((a, b) => (b.created ?? 0) - (a.created ?? 0));
    const list = getMessages(session_id)
    list.push(...sortMessages)
    saveMessages(session_id)
  };


  const doRetrySubmitMessage = async (retryMessage:RetrySubmitMessage) => {

    if (!retryMessage.session_id) {
      return
    }

    const sessionId = retryMessage.session_id
    const workspaceId = retryMessage.workspace_id
    const message = retryMessage.message
    const provider = retryMessage.provider
    const model = retryMessage.model
    const thinking_level = retryMessage.thinking_level

    const list = getMessages(sessionId);

    // reset stop flag is false
    const existing = list.find((item) => item.message_id === message.id);
    if (!existing) {
      console.error("Not find message.", {
        message_id: message.id,
        message,
      });

      throw new HttpRequestError("Not find message")
    }

    // ensure connect ok
    start();

    const {tenant_id, user_id} = options.identity();
    const request: AddMessageRequest = {
      tenant_id,
      user_id,
      workspace_id: workspaceId,
      session_id: sessionId,
      session_title: "",
      tools: [],
      messages: [],
      parent_message_id: message.id ?? null,
      llm: {provider: provider, model: model, thinking_level: thinking_level},
    };

    await options.apiClient().events.retry({sessionId: sessionId, body: request})

    existing.stop_flag = false
    saveMessages(sessionId)
    publish_listener(sessionId)
  };

  return {
    initLastPageMessages,
    enqueue,
    new_chat,
    start,
    stop,
    pendingCount: () => storage.loadQueue().length,
    messages: (sessionId) => getMessages(sessionId),
    clearAll: () => {
      stop();
      queues.clear();
      busySessions.clear();
      messages.clear();
      parentStreams.clear();
      listeners.clear();
      attempts.clear();
      storage.saveQueue([]);
    },
    remove_session: (sessionId) => {
      messages.delete(sessionId)
      storage.removeSession(sessionId)
      listeners.delete(sessionId)
      busySessions.delete(sessionId)
      for (const [messageId, pending] of queues) {
        if (pending.session_id === sessionId) {
          queues.delete(messageId)
          attempts.delete(messageId)
        }
      }
      persistQueue()
    },
    subscribe: (sessionId: string, listener: () => void) => {
      listeners.set(sessionId, listener);
      return () => {
        listeners.delete(sessionId);
      };
    },
    doRetrySubmitMessage
  };
}
