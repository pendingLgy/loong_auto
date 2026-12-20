import {
  AUTH_ENDPOINTS,
  bindEndpoints,
  BoundEndpoints,
  EndpointDef,
  EndpointExecutor, EVENT_ENDPOINTS, FILE_ENDPOINTS, HEALTH_ENDPOINTS,
  HttpRefreshTokenExpiredError, MESSAGE_ENDPOINTS, SESSION_CONFIG_ENDPOINTS, SESSION_ENDPOINTS,
  SUPPLIER_CONFIG_ENDPOINTS, TOOL_ENDPOINTS, WORKSPACE_ENDPOINTS, PLUGIN_ENDPOINTS
} from "@loong/web-api";
import {HttpClient} from "./http-client";
import {readAuthSession, saveAuthSession} from "../../store/auth";
import type {MessageKey} from "../i18n/en-US";
import {TokenManager} from "./refresh-token";


export interface DefaultExecutorOptions {
  baseUrl: string;
  timeoutMs?: number;
  /** 静态默认请求头 */
  defaultHeaders?: HeadersInit;
  onSessionExpired: () => void;
  tokenManager: TokenManager
}

export function createDefaultExecutor(
  options: DefaultExecutorOptions,
): EndpointExecutor {

  // 当前正在执行的请求上下文，供 headers 回调读取 endpoint / params
  let activeContext: { endpoint: unknown; params: unknown } = {
    endpoint: undefined,
    params: undefined,
  };

  const { tokenManager } = options

  const client = new HttpClient({
    baseUrl: options.baseUrl,
    timeoutMs: options.timeoutMs,
    headers: options.defaultHeaders,
    getAuthHeaders: () => tokenManager.getHeaders(),
    onRefreshToken: () => tokenManager.refresh(),
    onSessionExpired: options.onSessionExpired,
  });

  return {
    async execute<TReq, TRes>(
      ep: EndpointDef<TReq, TRes>,
      params: TReq,
    ): Promise<TRes> {
      const prevContext = activeContext;
      activeContext = { endpoint: ep, params };
      try {
        return await client.call(ep, params);
      } finally {
        activeContext = prevContext;
      }
    },
  };
}

export interface ServerApiClient {
  auth: BoundEndpoints<typeof AUTH_ENDPOINTS>;
  events: BoundEndpoints<typeof EVENT_ENDPOINTS>;
  files: BoundEndpoints<typeof FILE_ENDPOINTS>;
  health: BoundEndpoints<typeof HEALTH_ENDPOINTS>;
  message: BoundEndpoints<typeof MESSAGE_ENDPOINTS>;
  session: BoundEndpoints<typeof SESSION_ENDPOINTS>;
  sessionConfig: BoundEndpoints<typeof SESSION_CONFIG_ENDPOINTS>;
  supplierConfig: BoundEndpoints<typeof SUPPLIER_CONFIG_ENDPOINTS>;
  tools: BoundEndpoints<typeof TOOL_ENDPOINTS>;
  plugins: BoundEndpoints<typeof PLUGIN_ENDPOINTS>;
  workspace: BoundEndpoints<typeof WORKSPACE_ENDPOINTS>;
}

export function createServerApiClient(executor: EndpointExecutor): ServerApiClient {
  return {
    auth: bindEndpoints(executor, AUTH_ENDPOINTS),
    events: bindEndpoints(executor, EVENT_ENDPOINTS),
    files: bindEndpoints(executor, FILE_ENDPOINTS),
    health: bindEndpoints(executor, HEALTH_ENDPOINTS),
    message: bindEndpoints(executor, MESSAGE_ENDPOINTS),
    session: bindEndpoints(executor, SESSION_ENDPOINTS),
    sessionConfig: bindEndpoints(executor, SESSION_CONFIG_ENDPOINTS),
    supplierConfig: bindEndpoints(executor, SUPPLIER_CONFIG_ENDPOINTS),
    tools: bindEndpoints(executor, TOOL_ENDPOINTS),
    plugins: bindEndpoints(executor, PLUGIN_ENDPOINTS),
    workspace: bindEndpoints(executor, WORKSPACE_ENDPOINTS),
  };
}
