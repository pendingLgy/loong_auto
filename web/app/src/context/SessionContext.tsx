import {type Accessor, createSignal, onCleanup, onSettled} from "solid-js";
import type {SessionResponse} from "@loong/web-api";

import {createSimpleContext} from "./ContextHelper";
import {useServerContext} from "./ServerContext";
import {useLoginContext} from "./LoginContext";
import {createChatExecutor, type ChatExecutor} from "../runtime/session";
import {readAuthSession} from "../store/auth";
import {readServerConfig} from "../store/server";

export interface SessionContextValue {
  sessionItems: Accessor<SessionResponse[]>;
  sessionLoading: Accessor<boolean>;
  sessionError: Accessor<string | null>;
  sessionLoadFunc: (workspaceId: string) => Promise<void>;
  sessionClearFunc: () => void;
  sessionChatExecutor: ChatExecutor;
}

const sessionCtx = createSimpleContext<SessionContextValue>({
  name: "SessionContext",
  gate: true,
  init: () => {
    const {serverApiClient, serverUrl} = useServerContext();
    const {loginUser} = useLoginContext();

    const sessionChatExecutor = createChatExecutor({
      apiClient: () => serverApiClient(),
      serverUrl: () => serverUrl(),
      identity: () => {
        const user = loginUser();
        return {tenant_id: user?.tenant_id ?? "", user_id: user?.id ?? ""};
      },
      headers: () => {
        const auth = readAuthSession();
        const config = readServerConfig();
        const headers: Record<string, string> = {
          Origin: window.location.origin,
        };
        if (auth?.access_token) headers.Authorization = `Bearer ${auth.access_token}`;
        if (auth?.user_token) headers["X-User-Token"] = auth.user_token;
        if (config?.security_token) headers["X-Security-Token"] = config.security_token;
        return headers;
      },
    });

    const [sessionItems, setSessionItems] = createSignal<SessionResponse[]>([]);
    const [sessionLoading, setSessionLoading] = createSignal(false);
    const [sessionError, setSessionError] = createSignal<string | null>(null);
    let requestId = 0;

    const sessionClearFunc = () => {
      requestId += 1;
      setSessionItems([]);
      setSessionLoading(false);
      setSessionError(null);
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
        const result = await serverApiClient().session.list({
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

    onCleanup(() => {
      requestId += 1;
      sessionChatExecutor.stop();
    });

    onSettled(() => {
      const queueSize = sessionChatExecutor.pendingCount()
      if(queueSize > 0){
        sessionChatExecutor.start()
      }
    })

    return {
      sessionItems,
      sessionLoading,
      sessionError,
      sessionLoadFunc,
      sessionClearFunc,
      sessionChatExecutor,
    };
  },
});

export const useSessionContext = sessionCtx.use;
export const SessionProvider = sessionCtx.provider;
