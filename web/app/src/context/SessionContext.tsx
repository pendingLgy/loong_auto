import {type Accessor, createEffect, createSignal, onCleanup, onSettled, Setter} from "solid-js";
import type {SessionResponse, WorkspaceResponse} from "@loong/web-api";

import {createSimpleContext} from "./ContextHelper";
import {useServerContext} from "./ServerContext";
import {useLoginContext} from "./LoginContext";
import {type ChatExecutor, createChatExecutor} from "../runtime/session";
import {readAuthSession} from "../store/auth";
import {readServerConfig} from "../store/server";
import {readSessionTabs, saveSessionTabs} from "../store/session-tabs";

export interface SessionContextValue {
  sessionItems: Accessor<SessionResponse[]>;
  sessionTabs: Accessor<SessionResponse[]>;
  sessionPinnedIds: Accessor<Set<string>>;
  sessionOpenFunc: (session: SessionResponse) => void;
  sessionCloseFunc: (sessionId: string) => void;
  sessionPinToggleFunc: (sessionId: string) => void;
  sessionLoading: Accessor<boolean>;
  sessionError: Accessor<string | null>;
  connectionError: Accessor<string | null>;
  clearConnectionError: () => void;
  sessionLoadFunc: (workspaceId: string) => Promise<void>;
  sessionClearFunc: () => void;
  sessionChatExecutor: ChatExecutor;
  refreshWorkSpaceFunc: (workspaceId: string) => Promise<void>;
  setCreateChatSelectWorkspace: Setter<WorkspaceResponse | null>
  createChatSelectWorkspace: Accessor<WorkspaceResponse | null>
}

const sessionCtx = createSimpleContext<SessionContextValue>({
  name: "SessionContext",
  gate: true,
  init: () => {
    const {serverApiClient, tokenManager} = useServerContext();
    const {loginUser, loginSessionExpired} = useLoginContext();
    const [createChatSelectWorkspace, setCreateChatSelectWorkspace] = createSignal<WorkspaceResponse | null>(null);
    const [connectionError, setConnectionError] = createSignal<string | null>(null);

    const sessionChatExecutor = createChatExecutor({
      apiClient: () => serverApiClient,
      tokenManager: tokenManager,
      onSessionExpired: loginSessionExpired,
      onConnectionError: (attempt, maxAttempts) => {
        setConnectionError(`连接异常，正在重试 ${attempt}/${maxAttempts}`);
      },
      onConnectionFailed: (maxAttempts) => {
        setConnectionError(`连接异常，重试 ${maxAttempts} 次失败`);
      },
      onServerError: (message) => {
        setConnectionError(message ? `连接异常：${message}` : "连接异常");
      },
      onConnected: () => setConnectionError(null),
      identity: () => {
        const user = loginUser();
        return {tenant_id: user?.tenant_id ?? "", user_id: user?.id ?? ""};
      },
      headers: () => {
        const auth = readAuthSession();
        const config = readServerConfig();
        const headers: Record<string, string> = {};
        if (auth?.access_token) headers.Authorization = `Bearer ${auth.access_token}`;
        if (auth?.user_token) headers["X-User-Token"] = auth.user_token;
        if (config?.security_token) headers["X-Security-Token"] = config.security_token;
        return headers;
      },
    });

    const storedSessionTabs = readSessionTabs();
    const [sessionItems, setSessionItems] = createSignal<SessionResponse[]>([]);
    const [sessionTabs, setSessionTabs] = createSignal<SessionResponse[]>(
      storedSessionTabs?.tabs ?? [],
    );
    const [sessionPinnedIds, setSessionPinnedIds] = createSignal<Set<string>>(
      new Set<string>(storedSessionTabs?.pinned_ids ?? []),
    );
    const [sessionLoading, setSessionLoading] = createSignal(false);
    const [sessionError, setSessionError] = createSignal<string | null>(null);
    let requestId = 0;

    const sessionIdOf = (session: SessionResponse) =>
      session.session_id || session.id;

    const sessionOpenFunc = (session: SessionResponse) => {
      const id = sessionIdOf(session);
      if (!id) return;
      setSessionTabs((current) => {
        const index = current.findIndex((item) => sessionIdOf(item) === id);
        if (index === -1) return [...current, session];
        const next = [...current];
        next[index] = session;
        return next;
      });
    };

    const sessionCloseFunc = (sessionId: string) => {
      setSessionTabs((current) => current.filter((tab) =>
        (tab.session_id || tab.id) !== sessionId));
      setSessionPinnedIds((current) => {
        if (!current.has(sessionId)) return current;
        const next = new Set(current);
        next.delete(sessionId);
        return next;
      });
    };

    const sessionPinToggleFunc = (sessionId: string) => {
      setSessionPinnedIds((current) => {
        const next = new Set(current);
        if (next.has(sessionId)) next.delete(sessionId);
        else next.add(sessionId);
        return next;
      });
    };

    // 会话列表刷新后同步已打开标签的标题与工作区信息。
    createEffect(
      () => sessionItems(),
      (items) => {
        setSessionTabs((current) => current.map((tab) => {
          const id = sessionIdOf(tab);
          return items.find((item) => sessionIdOf(item) === id) ?? tab;
        }));
      },
    );

    createEffect(
      () => ({tabs: sessionTabs(), pinned: sessionPinnedIds()}),
      ({tabs, pinned}) => saveSessionTabs(tabs, pinned),
    );

    const sessionClearFunc = () => {
      requestId += 1;
      setSessionItems([]);
      setSessionTabs([]);
      setSessionPinnedIds(new Set<string>());
      setSessionLoading(false);
      setSessionError(null);
      setConnectionError(null);
    };

    const sessionLoadFunc = async (workspaceId: string) => {
      const currentRequest = ++requestId;
      if (!workspaceId) {
        setSessionItems([]);
        setSessionLoading(false);
        setSessionError(null);
        return;
      }

      setSessionLoading(true);
      setSessionError(null);
      try {
        const result = await serverApiClient.session.list({
          workspace_id: workspaceId,
          page: 1,
          page_size: 100,
        });
        if (currentRequest === requestId) setSessionItems(result.rows ?? []);
      } catch (reason) {
        if (currentRequest === requestId) {
          setSessionItems([]);
          setSessionError(reason instanceof Error ? reason.message : String(reason));
        }
      } finally {
        if (currentRequest === requestId) setSessionLoading(false);
      }
    };

    createEffect(
      () => loginUser()?.id ?? null,
      (userId, previousUserId) => {
        if (!previousUserId || userId) return;
        sessionChatExecutor.clearAll();
        setSessionTabs([]);
        setSessionPinnedIds(new Set<string>());
      },
    );

    onCleanup(() => {
      requestId += 1;
      sessionChatExecutor.stop();
    });

    onSettled(() => {
      sessionChatExecutor.start()
    })

    return {
      sessionItems,
      sessionTabs,
      sessionPinnedIds,
      sessionOpenFunc,
      sessionCloseFunc,
      sessionPinToggleFunc,
      sessionLoading,
      sessionError,
      connectionError,
      clearConnectionError: () => setConnectionError(null),
      sessionLoadFunc,
      sessionClearFunc,
      sessionChatExecutor,
      refreshWorkSpaceFunc: sessionLoadFunc,
      setCreateChatSelectWorkspace,
      createChatSelectWorkspace,
    };
  },
});

export const useSessionContext = sessionCtx.use;
export const SessionProvider = sessionCtx.provider;
