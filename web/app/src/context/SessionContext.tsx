import {type Accessor, createSignal, onCleanup} from "solid-js";
import type {SessionResponse} from "@loong/web-api";

import {createSimpleContext} from "./ContextHelper";
import {useServerContext} from "./ServerContext";

export interface SessionContextValue {
  sessionItems: Accessor<SessionResponse[]>;
  sessionLoading: Accessor<boolean>;
  sessionError: Accessor<string | null>;
  sessionLoadFunc: (workspaceId: string) => Promise<void>;
  sessionClearFunc: () => void;
}

const sessionCtx = createSimpleContext<SessionContextValue>({
  name: "SessionContext",
  gate: true,
  init: () => {
    const {serverApiClient} = useServerContext();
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
    });

    return {
      sessionItems,
      sessionLoading,
      sessionError,
      sessionLoadFunc,
      sessionClearFunc,
    };
  },
});

export const useSessionContext = sessionCtx.use;
export const SessionProvider = sessionCtx.provider;
