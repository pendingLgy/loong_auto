import {type Accessor, createSignal, onCleanup, onSettled, Setter} from "solid-js";

import {useLocaleContext} from "./LocaleContext";
import {clearAuthSession, readAuthSession, saveAuthSession} from "../store/auth";


import {clearServerConfig, readServerConfig, saveServerConfig,} from "../store/server";
import {createSimpleContext} from "./ContextHelper";
import {appEvents, EVENT_NAMES} from "../event-bus";
import {
  createDefaultExecutor,
  createServerApiClient,
  ServerApiClient
} from "../runtime/http/http-executor";
import {ApiConfig} from "../runtime/http/http-client";
import {HttpRefreshTokenExpiredError} from "@loong/web-api";
import {TokenManager} from "../runtime/http/refresh-token";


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
  testConnectionFunc: (token: string) => Promise<boolean>;
  saveAndConnectFunc: (token: string) => Promise<boolean>;
  disconnectServerFunc: () => void;
  serverSessionExpired: Accessor<boolean>;
  serverApiClient: ServerApiClient;
  openSeverConfig: Accessor<boolean>;
  setOpenSeverConfig: Setter<boolean>;
  tokenManager: TokenManager;
}

const serverCtx = createSimpleContext<ServerContextValue>({
  name: "ServerContext",
  gate: true,
  init: () => {
    const {locale, t} = useLocaleContext();
    const initial = readServerConfig();

    const [ready, setReady] = createSignal(false);
    const serverUrl = () => window.location.origin;
    const [serverSecurityToken, setServerSecurityToken] = createSignal(initial?.security_token ?? "");

    // 同源部署下服务地址固定为当前页面；是否连通由健康检查决定。
    const [serverConfigured, setServerConfigured] = createSignal(false);
    const [serverConnected, setServerConnected] = createSignal(false);
    const [serverChecking, setServerChecking] = createSignal(false);
    const [serverConnectionFailed, setServerConnectionFailed] = createSignal(false);
    const [serverSessionExpired, setServerSessionExpired] = createSignal(false);
    const [baseConfig, setBaseConfig] = createSignal<ApiConfig>();
    const [openSeverConfig, setOpenSeverConfig] = createSignal(false);

    const defaultApiConfig: ApiConfig = {
      baseUrl: "",
      securityToken: serverSecurityToken(),
      locale: locale(),
      translate: t,
      timeoutMs: 5_000
    }

    const handleSessionExpiredFunc = () => {
      if (serverSessionExpired()) return;
      clearAuthSession();
      setServerSessionExpired(true);
    };

    const doRefreshToken = async ():Promise<string> => {
      const session = readAuthSession();
      if (!session?.refresh_token) {
        throw new HttpRefreshTokenExpiredError();
      }
      return await serverApiClient.auth.refreshToken({
        body: {
          refresh_token: session.refresh_token,
        }
      });
    }


    const tokenManager = new TokenManager({
      getAuthHeaders: async (): Promise<Headers> => {
        const authSession = readAuthSession();
        const authHeader = new Headers();
        if (authSession?.access_token) {
          authHeader.set("Authorization", `Bearer ${authSession.access_token}`);
        }
        if (authSession?.sub_id) {
          authHeader.set("X-Sub-Id", authSession.sub_id);
        }
        if (authSession?.user) {
          authHeader.set("X-Tenant-Id", authSession.user.tenant_id);
          authHeader.set("X-User-Id", authSession.user.id);
        }

        const securityToken = baseConfig()?.securityToken;
        if (securityToken) {
          authHeader.set("X-Security-Token", securityToken);
        }

        const currentLocale = typeof locale === "function" ? locale() : locale;
        if (currentLocale) {
          authHeader.set("Accept-Language", currentLocale);
        }

        authHeader.set("X-Platform", "web");
        return authHeader;
      },
      refreshToken: async () => {
        const session = readAuthSession();
        if (!session?.refresh_token) {
          throw new HttpRefreshTokenExpiredError();
        }
        const nextToken = await doRefreshToken();
        if (!nextToken) {
          throw new HttpRefreshTokenExpiredError("Login Expired");
        }
        saveAuthSession({...session, access_token: nextToken});
        return nextToken;
      },
      onSessionExpired: handleSessionExpiredFunc,
    });

    const httpExecutor = createDefaultExecutor({
      baseUrl: "",
      timeoutMs: baseConfig()?.timeoutMs || 5_000,
      defaultHeaders: {},
      tokenManager:tokenManager,
      onSessionExpired: handleSessionExpiredFunc,
    });

    const serverApiClient: ServerApiClient = createServerApiClient(httpExecutor);

    const testConnectionFunc = async (token: string): Promise<boolean> => {
      const prevConfig = baseConfig();
      setServerChecking(true);
      await setBaseConfig({
        baseUrl: "",
        securityToken: token,
        locale: locale(),
        translate: t,
        timeoutMs: 5000
      });

      try {
        await serverApiClient.health.securityToken()
        setServerConfigured(true);
        setServerSessionExpired(false);
        setServerConnected(true);
        setServerConnectionFailed(false);
        return true;
      } catch (error) {
        setServerConnected(false);
        setServerSessionExpired(true);
        setServerConnectionFailed(true);
        setBaseConfig(prevConfig);
        throw error;
      } finally {
        setServerChecking(false);
      }
    };

    const checkConnectionFunc = async (): Promise<boolean> => {
      try {
        return await testConnectionFunc(serverSecurityToken());
      } catch {
        setServerConnectionFailed(true);
        return false;
      }
    };

    const saveAndConnectFunc = async (token: string): Promise<boolean> => {
      const ok = await testConnectionFunc(token);
      if (!ok) return false;
      const saved = saveServerConfig({security_token: token});
      setServerSecurityToken(saved.security_token);
      setServerConfigured(true);
      setServerConnectionFailed(false);
      return true;
    };

    const disconnectServerFunc = (): void => {
      clearServerConfig();
      setServerSecurityToken("");
      setServerConfigured(false);
      setServerConnected(false);
      setServerConnectionFailed(false);
      setBaseConfig(defaultApiConfig);
    };

    const offExitClient = appEvents.on(
      EVENT_NAMES.auth.exitClient,
      disconnectServerFunc,
    );
    onCleanup(offExitClient);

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
      tokenManager
    };
  },
});

export const useServerContext = serverCtx.use
export const ServerProvider = serverCtx.provider
