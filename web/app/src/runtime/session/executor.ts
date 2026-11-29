import type {AddMessageRequest} from "@loong/web-api";

import {createSseEventConnection, type SseEvent, type SseEventConnection} from "./sse";
import {type ChatStorage, createChatStorage} from "./storage";
import type {
  ChatExecutor,
  ChatExecutorOptions,
  EnqueueChatMessage,
  LocalChatMessage,
  LoopChatMessage,
  LoopEvent,
  PendingChatMessage,
} from "./types";

const IDLE_CLOSE_MS = 10_000;
const RECONNECT_MS = 1_000;
const COMPENSATION_MS = 3_000;
const CONNECT_TIMEOUT_MS = 5_000;
const MAX_SUBMIT_ATTEMPTS = 3;

interface Connection {
  sse: SseEventConnection;
  connected: boolean;
  idleTimer?: ReturnType<typeof setTimeout>;
  handshakeTimer?: ReturnType<typeof setTimeout>;
}

function newId(prefix: string): string {
  return `${prefix}-${crypto.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`}`;
}

function errorMessage(reason: unknown): string {
  return reason instanceof Error ? reason.message : String(reason);
}

/** 创建聊天消息队列与 SSE 处理 pipeline。 */
export function createChatExecutor(options: ChatExecutorOptions): ChatExecutor {
  const storage: ChatStorage = createChatStorage(options.storage ?? window.localStorage);
  const clientId = newId("web");
  const queues = new Map<string, PendingChatMessage>();
  const busySessions = new Set<string>();
  const sessionWorkspaceIds = new Map<string, string>();
  const messages = new Map<string, LocalChatMessage[]>();
  let connection: Connection | undefined;
  let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
  let compensationTimer: ReturnType<typeof setInterval> | undefined;
  const attempts = new Map<string, number>();
  let queuesLoaded = false;
  let stopped = false;

  const notify = () => options.onChange?.();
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
    const list = getMessages(pending.sessionId);
    list.push({
      id: pending.messageId,
      sessionId: pending.sessionId,
      role: "user",
      content: pending.content,
      status: "start",
      history: false,
      createdAt: new Date().toISOString(),
    });
    saveMessages(pending.sessionId);
  };

  const appendAssistant = (
    sessionId: string,
    message: LoopChatMessage,
    index: number,
  ) => {
    const id = typeof message.id === "string" && message.id
      ? message.id
      : `assistant-${sessionId}-${index}`;
    const content = typeof message.content === "string" ? message.content : "";
    if (!content) return;

    const status = typeof message.status === "string" ? message.status : "stop";
    const list = getMessages(sessionId);
    const existing = list.find((item) => item.id === id);

    if (status === "start" || status === "running") {
      if (existing) {
        existing.content += content;
        existing.status = status;
        existing.history = false;
      } else {
        list.push({
          id,
          sessionId,
          role: "assistant",
          content,
          status,
          history: false,
          createdAt: new Date().toISOString(),
        });
      }
    } else if (existing) {
      existing.content = content;
      existing.status = status;
      existing.history = true;
    } else {
      list.push({
        id,
        sessionId,
        role: "assistant",
        content,
        status,
        history: true,
        createdAt: new Date().toISOString(),
      });
    }
    saveMessages(sessionId);
  };

  const applyMessages = (sessionId: string, messages: LoopChatMessage[] | undefined) => {
    if (!Array.isArray(messages)) return;
    messages.forEach((message, index) => {
      if (message.role !== "assistant") return;
      appendAssistant(sessionId, message, index);
    });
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

  const startCompensation = () => {
    if (compensationTimer) return;
    compensationTimer = setInterval(() => {
      if (stopped) return;
      if (!hasWork()) return;
      if (!connection) {
        connect();
        return;
      }
      if (connection.connected && busySessions.size === 0 && queues.size > 0) {
        void drain();
      }
    }, COMPENSATION_MS);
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
      const {tenantId, userId} = options.identity();
      const request: AddMessageRequest = {
        tenant_id: tenantId,
        user_id: userId,
        workspace_id: pending.workspaceId,
        session_id: pending.sessionId,
        session_title: pending.sessionTitle,
        llm: {provider: pending.provider, model: pending.model},
        tools: [],
        messages: [{
          id: pending.messageId,
          role: "user",
          content: pending.content,
        }],
      };
      await options.apiClient().events.submit({
        sessionId: pending.sessionId,
        request,
      });
      queues.delete(pending.messageId);
      attempts.delete(pending.messageId);
      persistQueue();
      notify();
    } catch (reason) {
      const count = (attempts.get(pending.messageId) ?? 0) + 1;
      attempts.set(pending.messageId, count);
      if (count >= MAX_SUBMIT_ATTEMPTS) {
        queues.delete(pending.messageId);
        attempts.delete(pending.messageId);
      }
      persistQueue();
      busySessions.delete(pending.sessionId);
      report(reason);
      notify();
      setTimeout(() => {
        if (stopped) return;
        if (connection?.connected) void drain();
        else connect();
      }, RECONNECT_MS);
    }
  };

  const drain = async () => {
    if (busySessions.size > 0) return;
    const next = queues.values().next().value;
    if (!next) return;
    busySessions.add(next.sessionId);
    sessionWorkspaceIds.set(next.sessionId, next.workspaceId);
    notify();
    await submitPending(next);
  };

  const connect = () => {
    if (stopped || connection || !hasWork()) return;
    const url = new URL("/api/cloud/sse/subscribe", options.serverUrl());
    url.searchParams.set("clientId", clientId);

    const current: Connection = {
      sse: {close: () => undefined, closed: () => false},
      connected: false,
    };

    const headers = new Headers(options.headers?.());

    current.handshakeTimer = setTimeout(() => {
      if (connection === current && !current.connected) current.sse.close();
    }, CONNECT_TIMEOUT_MS);

    const sse = createSseEventConnection({
      url: url.toString(),
      headers,
      onOpen: () => {
        if (connection !== current) return;
        clearHandshakeTimer(current);
        current.connected = true;
        notify();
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
        notify();
        if (!stopped && hasWork()) {
          reconnectTimer = setTimeout(() => {
            reconnectTimer = undefined;
            connect();
          }, RECONNECT_MS);
        }
      },
    });

    current.sse = sse;
    connection = current;
    notify();
  };

  const handleEvent = (current: Connection, event: SseEvent) => {
    if (connection !== current) return;
    let payload: LoopEvent;
    try {
      payload = JSON.parse(event.data) as LoopEvent;
    } catch {
      return;
    }

    const type = event.event && event.event !== "message"
      ? event.event
      : payload.last_message_event || "message";
    if (type === "all_messages") return;
    if (type === "heartbeat") {
      scheduleIdleClose(current);
      return;
    }
    clearIdleTimer(current);
    if (type === "connected") {
      clearHandshakeTimer(current);
      current.connected = true;
      notify();
      void drain();
    }

    const sessionId = typeof payload.session_id === "string" ? payload.session_id : "";
    if (!sessionId) return;
    if (payload.messages) applyMessages(sessionId, payload.messages);
    if (payload.tool_call_messages) applyMessages(sessionId, payload.tool_call_messages);

    if (type === "tool_calling" || type === "stop") {
      busySessions.delete(sessionId);
      notify();
      void drain();
    }
  };

  const start = () => {
    if (queuesLoaded) return;
    queuesLoaded = true;
    for (const item of storage.loadQueue()) {
      queues.set(item.messageId, item);
    }
    startCompensation();
    if (queues.size > 0) {
      connect();
      notify();
    }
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
      clearHandshakeTimer(connection);
      clearIdleTimer(connection);
      connection.sse.close();
      connection = undefined;
    }
    notify();
  };

  return {
    enqueue: (message: EnqueueChatMessage) => {
      const pending: PendingChatMessage = {
        messageId: newId("user"),
        sessionId: message.sessionId,
        workspaceId: message.workspaceId,
        sessionTitle: message.sessionTitle,
        provider: message.provider,
        model: message.model,
        content: message.content,
      };
      appendUserMessage(pending);
      queues.set(pending.messageId, pending);
      persistQueue();
      notify();
      startCompensation();
      connect();
    },
    start,
    stop,
    isStreaming: () => busySessions.size > 0,
    pendingCount: () => queues.size,
    messages: (sessionId) => getMessages(sessionId),
  };
}
