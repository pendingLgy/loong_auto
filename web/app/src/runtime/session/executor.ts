import {
  AddMessageRequest,
  MessageRoles,
  MessageStatus,
  ToolCall,
  ToolInfoResponse
} from "@loong/web-api";
import {createSseEventConnection, type SseEvent, type SseEventConnection} from "./sse";
import {type ChatStorage, createChatStorage} from "./storage";
import {
  EnqueueChatMessage,
  LocalChatMessage,
  LoopChatMessage,
  LoopEvent,
  PendingChatMessage,
} from "./types";
import {
  markExecutedToolCalls, markToolSubmitFlag,
  mergeToolCallsByKey,
  mergeToolMessageArray,
  newId,
  toLocalToolResult
} from "./sse-message-util";
import {ServerApiClient} from "../http/http-executor";
import {TokenManager} from "../http/refresh-token";
import {toErrorMessage} from "../http/http-client";

const IDLE_CLOSE_MS = 40_000;
const RECONNECT_MS = 1_000;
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
}

export interface ChatExecutor {
  initLastPageMessages: (session_id: string, messages: LocalChatMessage[]) => void;
  enqueue: (message: EnqueueChatMessage) => void;
  new_chat: (message: EnqueueChatMessage) => Promise<string | undefined>;
  start: () => void;
  stop: () => void;
  pendingCount: () => number;
  messages: (sessionId: string) => LocalChatMessage[];
  saveToolResult: (sessionId: string, parentMessageId: string, result: ToolInfoResponse) => void;
  remove_session: (sessionId: string) => void;
  clearAll: () => void;
  subscribe: (sessionId: string, listener: () => void) => () => void;
}

interface Connection {
  sse: SseEventConnection;
  connected: boolean;
  idleTimer?: ReturnType<typeof setTimeout>;
  handshakeTimer?: ReturnType<typeof setTimeout>;
}

/** 创建聊天消息队列与 SSE 处理 pipeline。 */
export function createChatExecutor(options: ChatExecutorOptions): ChatExecutor {
  const storage: ChatStorage = createChatStorage(window.localStorage);
  const clientId = newId("web");

  const queues = new Map<string, PendingChatMessage>();
  const busySessions = new Set<string>();
  const messages = new Map<string, LocalChatMessage[]>();
  const parentStreams = new Map<string, string>();
  const listeners = new Map<string, () => void>();
  let connection: Connection | undefined;
  let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
  let compensationTimer: ReturnType<typeof setInterval> | undefined;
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


  const hasWork = () => queues.size > 0 || busySessions.size > 0;

  const clearIdleTimer = (current: Connection) => {
    if (current.idleTimer) {
      clearTimeout(current.idleTimer);
      current.idleTimer = undefined;
    }
  };

  const clearHandshakeTimer = (current: Connection) => {
    if (current.handshakeTimer) {
      clearTimeout(current.handshakeTimer);
      current.handshakeTimer = undefined;
    }
  };

  const scheduleIdleClose = (current: Connection) => {
    if (hasWork() || current.idleTimer) return;
    current.idleTimer = setTimeout(() => {
      current.idleTimer = undefined;
      current.sse.close();
    }, IDLE_CLOSE_MS);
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
      clearIdleTimer(connection);
      drain()
      return;
    }

    const query = new URLSearchParams({clientId});
    const url = `/api/cloud/sse/subscribe?${query.toString()}`;

    const current: Connection = {
      sse: {close: () => undefined, closed: () => false},
      connected: false,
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
        void drain();
      },
      onEvent: (event) => handleEvent(current, event),
      onError: (reason) => report(reason),
      onClose: () => {
        if (connection !== current) return;
        clearHandshakeTimer(current);
        clearIdleTimer(current);
        current.connected = false;
        connection = undefined;
        if (hasWork()) {
          reconnectTimer = setTimeout(() => {
            reconnectTimer = undefined;
            connect();
          }, RECONNECT_MS);
        }
      },
    });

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

  const appendStartEvent = (payload: LoopEvent) => {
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
      finish_reason: message.finish_reason,
      status: MessageStatus.START,
      tool_calls: message.tool_calls,
      tool_call_id: message.tool_call_id,
      role: MessageRoles.ASSISTANT,
      content: "",
      history: false,
      streaming: true,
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
    const parent_msg = list.find((item) => item.id === message.parent_message_id);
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

    const existing = list.find((item) => item.id === message.id);
    if (existing) {
      existing.content = end_flag ? content : existing.content + content;
      Object.assign(existing, fields);
      parent_msg.content = existing.content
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

      parent_msg.content = content
    }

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

    saveMessages(sessionId);
  }

  const appendToolCallingEvent = (payload: LoopEvent) => {
    if (!Array.isArray(payload.messages)) return;
    if (!payload.session_id) return;

    const sessionId = payload.session_id;
    const message: LoopChatMessage = payload.messages[0]

    const fields = {
      message_id: message.id,
      session_id: payload.session_id,
      role: message.role,
      parent_message_id: message.parent_message_id ?? null,
      model: message.model ?? null,
      created: message.created ?? Math.floor(Date.now() / 1000),
      finish_reason: message.finish_reason ?? "tool_calls",
      status: message.status ?? MessageStatus.TOOL_CALLING,
      content: message.content ?? "",
      tool_calls: (payload.tool_calls ?? null) as ToolCall[] | null,
      tool_call_messages: (payload.tool_call_messages ?? null) as LocalChatMessage[] | null,
      remote_tool_calls: (payload.remote_tool_calls ?? null) as ToolCall[] | null,
      tool_call_id: message.tool_call_id ?? null,
      history: true,
      streaming: false,
    } as LocalChatMessage;

    const list = getMessages(sessionId);
    const existing = list.find((item) => item.message_id === message.id);
    if (existing) {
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
    const parent_msg = list.find((item) => item.id === message.parent_message_id);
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
      tool_call_id: message.tool_call_id
    }
    const content = message.content ?? "";

    let newToolCalled:LocalChatMessage
    const existing = list.find((item) => item.id === message.id);
    if (existing) {
      existing.content = content
      Object.assign(existing, fields);
      newToolCalled = existing
    } else {
      newToolCalled = {
        id: message.id,
        message_id: message.id,
        parent_message_id: message.parent_message_id ?? null,
        session_id: sessionId,
        ...fields,
        role: MessageRoles.TOOL,
        content,
      } as LocalChatMessage

      list.push(newToolCalled);
    }

    const toolCallMessage = toLocalToolResult(newToolCalled)
    const results = [...(parent_msg.tool_call_messages ?? [])];
    const index = results.findIndex((item) =>
      (toolCallMessage.tool_call_id && String(item.tool_call_id ?? "") === String(toolCallMessage.tool_call_id)));

    if (index >= 0) results[index] = toolCallMessage;
    else results.push(toolCallMessage);

    parent_msg.tool_call_messages = results;

    saveMessages(sessionId);

  }

  const appendErrorMessage = (payload: LoopEvent) => {
    if (!Array.isArray(payload.messages)) return;
    if (!payload.session_id) return;

    const sessionId = payload.session_id;
    const type = payload.last_message_event;
    const message: LoopChatMessage = payload.messages[0]

    const list = getMessages(sessionId);

    const existing:LocalChatMessage = {
      id: message.id,
      message_id: message.id,
      parent_message_id: message.parent_message_id ?? null,
      session_id: sessionId,
      model: message.model ?? null,
      created: message.created ?? Math.floor(Date.now() / 1000),
      finish_reason: message.finish_reason ?? null,
      status: type ?? MessageStatus.ERROR,
      tool_calls: message.tool_calls ?? null,
      tool_call_id: message.tool_call_id ?? null,
      history: true,
      streaming: false,
      role: MessageRoles.ASSISTANT,
      content: message.content ?? "",
    }

    list.push(existing);

    const parent_msg = list.find((item) => item.id === message.parent_message_id);
    if (parent_msg) {
      parent_msg.content += message.content
      parent_msg.stop_flag = true
    }

    saveMessages(sessionId)
  }

  const appendParentStopMessage = (payload: LoopEvent) => {
    if (!Array.isArray(payload.messages)) return;
    if (!payload.session_id) return;

    const type = payload.last_message_event;
    const sessionId = payload.session_id;
    const message: LoopChatMessage = payload.messages[0]

    const list = getMessages(sessionId);
    const existing = list.find((item) => item.message_id === message.id);
    if (!existing) {
      console.error("Not find message.", {
        message_id: message.id,
        payload,
      });
      return;
    }

    if (existing && existing.parent_message_id){
      const parent_msg = list.find((item) => item.id === message.parent_message_id);
      if (parent_msg) {
        parent_msg.content += message.content
        parent_msg.stop_flag = true
      }

    } else {
      existing.content += message.content
      existing.stop_flag = true
    }

    saveMessages(sessionId)
  }


  const mergeParentToolsData = (payload: LoopEvent) => {
    if (!Array.isArray(payload.messages)) return;
    if (!payload.session_id) return;

    const sessionId = payload.session_id;
    const message: LoopChatMessage = payload.messages[0]

    const list = getMessages(sessionId);
    const child = list.find((item) => item.message_id === message.id);
    if (!child) {
      console.error("Not find message.", {
        message_id: message.id,
        payload,
      });
      return;
    }
    // must be have parent_message_id
    const parent_msg = list.find((item) => item.id === message.parent_message_id || item.id === message.id);
    if (!parent_msg) {
      console.error("Not find parent message.", {
        message_id: message.id,
        payload,
      });
      return;
    }

    const tool_call_messages: LocalChatMessage[] = [];

    if (child.role === MessageRoles.TOOL) {
      tool_call_messages.push(toLocalToolResult(child));
    } else if (child.tool_call_messages?.length) {
      tool_call_messages.push(...child.tool_call_messages);
    }

    parent_msg.tool_calls = mergeToolCallsByKey(parent_msg.tool_calls, child.tool_calls);
    parent_msg.remote_tool_calls = mergeToolCallsByKey(parent_msg.remote_tool_calls, child.remote_tool_calls);
    parent_msg.tool_call_messages = mergeToolMessageArray(parent_msg.tool_call_messages, tool_call_messages);

    markExecutedToolCalls(parent_msg)
    markToolSubmitFlag(parent_msg)
    saveMessages(sessionId);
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

    // end flag
    if (type === MessageStatus.ALL_MESSAGES){
      return
    }
    if (type === MessageStatus.STOP) {
      appendParentStopMessage(payload)
      scheduleIdleClose(current);
      if (payload.session_id) {
        publish_listener(payload.session_id)
      }
      return;
    } else if (type === MessageStatus.ERROR) {
      appendErrorMessage(payload)
      scheduleIdleClose(current);
      if (payload.session_id) {
        publish_listener(payload.session_id)
      }
      return;
    }

    if (type === MessageStatus.CONNECTED) {
      clearHandshakeTimer(current);
      current.connected = true;
    }

    const sessionId = payload.session_id;
    if (!type || !sessionId || type === MessageStatus.ALL_MESSAGES) {
      return;
    }

    try {

      // receive empty content message
      if (type === MessageStatus.START) {
        clearIdleTimer(current);
        appendStartEvent(payload)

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
        mergeParentToolsData(payload)
      } else if (type === MessageStatus.TOOL_CALLED) {
        appendToolCalledEvent(payload)
        mergeParentToolsData(payload)
      }
    } catch (e) {
      console.error(e)
    } finally {
      publish_listener(sessionId)
    }

  };

  const start = () => {
    connect();
  };

  const stop = () => {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = undefined;
    }
    if (compensationTimer) {
      clearInterval(compensationTimer);
      compensationTimer = undefined;
    }
    if (connection) {
      clearHandshakeTimer(connection);
      clearIdleTimer(connection);
      connection.sse.close();
      connection = undefined;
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

  return {
    initLastPageMessages,
    enqueue,
    new_chat,
    start,
    stop,
    pendingCount: () => storage.loadQueue().length,
    messages: (sessionId) => getMessages(sessionId),
    saveToolResult: (sessionId, parentMessageId, result) => {

      const toolMessage: LoopChatMessage = {
        id: result.id,
        parent_message_id: result.parent_message_id || parentMessageId,
        model: result.model ?? "",
        created: Math.floor(Date.now() / 1000),
        role: result.role ?? MessageRoles.TOOL,
        finish_reason: result.finish_reason ?? "",
        status: MessageStatus.TOOL_CALLED,
        content: result.content ?? "",
        tool_call_id: result.tool_call_id ?? "",
      };

      const payload: LoopEvent = {
        session_id: sessionId,
        error: false,
        last_message_event: MessageStatus.TOOL_CALLED,
        messages: [toolMessage],
      }

      appendToolCalledEvent(payload)
      mergeParentToolsData(payload)

    },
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
  };
}
