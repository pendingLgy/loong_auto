import {type Accessor, createMemo, createSignal, onSettled, Setter} from "solid-js";
import {type ApiConfig, DEFAULT_API_CONFIG} from "../runtime/http";

import {createWrappedApiClient} from "../runtime/http_client_wrap";

import {useLocaleContext} from "./LocaleContext";
import {clearAuthSession} from "../store/auth";

import {
  clearServerConfig,
  DEFAULT_SERVER_URL,
  readServerConfig,
  saveServerConfig,
} from "../store/server";
import {createSimpleContext} from "./ContextHelper";


export interface ServerContextValue {
  ready: Accessor<boolean>;
  serverUrl: Accessor<string>;
  serverSecurityToken: Accessor<string>;
  serverConfigured: Accessor<boolean>;
  serverConnected: Accessor<boolean>;
  serverChecking: Accessor<boolean>;
  serverConnectionFailed: Accessor<boolean>;
  clearConnectionFailedFunc: () => void;
  checkConnectionFunc: () => Promise<boolean>;
  testConnectionFunc: (url: string, token: string) => Promise<boolean>;
  saveAndConnectFunc: (url: string, token: string) => Promise<boolean>;
  disconnectServerFunc: () => void;
  serverSessionExpired: Accessor<boolean>;
  serverApiClient: Accessor<ReturnType<typeof createWrappedApiClient>>;
  openSeverConfig: Accessor<boolean>;
  setOpenSeverConfig: Setter<boolean>;
}

const serverCtx = createSimpleContext<ServerContextValue>({
  name: "ServerContext",
  gate: true,
  init: () => {
    const {locale, t} = useLocaleContext();
    const initial = readServerConfig();

    const [ready, setReady] = createSignal(false);
    const [serverUrl, setServerUrl] = createSignal(initial?.url ?? DEFAULT_SERVER_URL);
    const [serverSecurityToken, setServerSecurityToken] = createSignal(initial?.security_token ?? "");
    const [serverConfigured, setServerConfigured] = createSignal(initial !== null);
    const [serverConnected, setServerConnected] = createSignal(false);
    const [serverChecking, setServerChecking] = createSignal(false);
    const [serverConnectionFailed, setServerConnectionFailed] = createSignal(false);
    const [serverSessionExpired, setServerSessionExpired] = createSignal(false);
    const [baseConfig, setBaseConfig] = createSignal<Partial<ApiConfig>>({});
    const [openSeverConfig, setOpenSeverConfig] = createSignal(false);

    const handleSessionExpiredFunc = () => {
      if (serverSessionExpired()) return;
      clearAuthSession();
      setServerSessionExpired(true);
    };

    const apiConfig = createMemo<ApiConfig>(() => ({
      ...DEFAULT_API_CONFIG,
      ...baseConfig(),
      locale: locale(),
      translate: t,
    }));

    const serverApiClient = createMemo(() =>
      createWrappedApiClient({
        override: apiConfig(),
        onError: (_msg) => {
        },
        onSessionExpired: handleSessionExpiredFunc,
      }),
    );

    const testConnectionFunc = async (url: string, token: string): Promise<boolean> => {
      const prevConfig = baseConfig();
      setServerChecking(true);
      await setBaseConfig({
        ...prevConfig,
        baseUrl: url,
        securityToken: token,
        locale: locale(),
        translate: t,
      });

      try {
        await serverApiClient().health.securityToken();
        setServerConnected(true);
        setServerConnectionFailed(false);
        return true;
      } catch (error) {
        setServerConnected(false);
        setServerConnectionFailed(true);
        setBaseConfig(prevConfig);
        throw error;
      } finally {
        setServerChecking(false);
      }
    };

    const checkConnectionFunc = async (): Promise<boolean> => {
      if (!serverConfigured()) return false;
      try {
        return await testConnectionFunc(serverUrl(), serverSecurityToken());
      } catch {
        setServerConnectionFailed(true);
        return false;
      }
    };

    const saveAndConnectFunc = async (url: string, token: string): Promise<boolean> => {
      const ok = await testConnectionFunc(url, token);
      if (!ok) return false;
      const saved = saveServerConfig({url, security_token: token});
      setServerUrl(saved.url);
      setServerSecurityToken(saved.security_token);
      setServerConfigured(true);
      setServerConnectionFailed(false);
      return true;
    };

    const disconnectServerFunc = (): void => {
      clearServerConfig();
      setServerUrl(DEFAULT_SERVER_URL);
      setServerSecurityToken("");
      setServerConfigured(false);
      setServerConnected(false);
      setServerConnectionFailed(false);
      setBaseConfig({locale: locale(), translate: t});
    };

    onSettled(() => {
      void checkConnectionFunc().finally(() => {
        setReady(true);
      });
    });

    return {
      ready,
      serverUrl,
      serverSecurityToken,
      serverConfigured,
      serverConnected,
      serverChecking,
      serverConnectionFailed,
      clearConnectionFailedFunc: () => setServerConnectionFailed(false),
      checkConnectionFunc,
      testConnectionFunc,
      saveAndConnectFunc,
      disconnectServerFunc,
      serverSessionExpired,
      serverApiClient,
      openSeverConfig,
      setOpenSeverConfig,
    };
  },
});

export const useServerContext = serverCtx.use
export const ServerProvider = serverCtx.provider
