import {type Accessor, createSignal, onCleanup, onSettled} from "solid-js";

import {createSimpleContext} from "./ContextHelper";
import {useServerContext} from "./ServerContext";
import {useLoginContext} from "./LoginContext";
import {type ChatExecutor, createChatExecutor} from "../runtime/session";
import {readAuthSession} from "../store/auth";
import {readServerConfig} from "../store/server";

export interface ChatContextValue {
  sessionChatExecutor: ChatExecutor;
  connectionError: Accessor<string | null>;
  clearConnectionError: () => void;
}

const chatCtx = createSimpleContext<ChatContextValue>({
  name: "ChatContext",
  gate: true,
  init: () => {
    const {serverApiClient, tokenManager} = useServerContext();
    const {loginUser, loginSessionExpired} = useLoginContext();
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
        if (auth?.sub_id) headers["X-Sub-Id"] = auth.sub_id;
        if (auth?.user) {
          headers["X-Tenant-Id"] = auth.user.tenant_id;
          headers["X-User-Id"] = auth.user.id;
        }
        if (config?.security_token) headers["X-Security-Token"] = config.security_token;

        headers["X-Platform"] = "web";
        return headers;
      },
    });

    onCleanup(() => {
      sessionChatExecutor.stop();
    });

    onSettled(() => {
      sessionChatExecutor.start()
    })

    return {
      sessionChatExecutor,
      connectionError,
      clearConnectionError: () => setConnectionError(null),
    };
  },
});

export const useChatContext = chatCtx.use;
export const ChatProvider = chatCtx.provider;
