import {
  compileEndpointRequest,
  type EndpointDef,
  type HttpMethod, HttpRequestError, HttpTimeoutError, HttpUnauthorizedError,
  parseEndpointResponse,
} from "@loong/web-api";
import {MessageKey} from "../i18n/en-US";


export function toErrorMessage(error: unknown): string {
  if (error instanceof HttpRequestError) {
    if (error.data){
      return error.data.msg || error.message
    } else {
      return error.message;
    }
  }
  if (error instanceof Error) return error.message;
  return String(error);
}

type TranslateParams = Record<string, string | number>;

export interface HttpTranslate {
  (key: MessageKey, fallback?: string, params?: TranslateParams): string;

  (key: MessageKey, params?: TranslateParams): string;
}

export interface ApiConfig {
  baseUrl: "",
  timeoutMs?: number;
  token?: string;
  userToken?: string;
  securityToken?: string;
  locale?: string;
  /** 文案翻译函数；不传时使用中文兜底。 */
  translate?: HttpTranslate;
}

export interface HttpClientConfig {
  baseUrl: string;
  timeoutMs?: number;
  headers?: HeadersInit | undefined;
  getAuthHeaders: () => HeadersInit | undefined | Promise<HeadersInit | undefined>;
  onRefreshToken?: () => Promise<string | void>;
  onSessionExpired?: () => void;
}

const DEFAULT_TIMEOUT_MS = 5_000;

function buildUrl(
  baseUrl: string,
  path: string,
  query?: Record<string, string | number | boolean | null | undefined>,
): string {
  const target = baseUrl ? new URL(path, baseUrl) : new URL(path, window.location.origin);
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== null) {
      target.searchParams.set(key, String(value));
    }
  }
  return baseUrl ? target.toString() : `${target.pathname}${target.search}`;
}

function isBodyInit(value: unknown): value is BodyInit {
  return (
    typeof value === "string"
    || value instanceof FormData
    || value instanceof Blob
    || value instanceof URLSearchParams
  );
}

export class HttpClient {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;
  private readonly headers: HeadersInit | undefined;
  private readonly fetcher: typeof fetch;
  private readonly getAuthHeaders?: HttpClientConfig["getAuthHeaders"];
  private readonly onRefreshToken?: HttpClientConfig["onRefreshToken"];
  private readonly onSessionExpired?: HttpClientConfig["onSessionExpired"];
  private refreshInflight: Promise<string | void> | null = null;

  constructor(config: HttpClientConfig) {
    this.baseUrl = config.baseUrl;
    this.timeoutMs = config.timeoutMs ?? DEFAULT_TIMEOUT_MS;
    this.headers = config.headers;
    this.fetcher = fetch.bind(globalThis);
    this.getAuthHeaders = config.getAuthHeaders;
    this.onRefreshToken = config.onRefreshToken;
    this.onSessionExpired = config.onSessionExpired;
  }

  private async sendOnce(
    path: string,
    method: HttpMethod,
    options: {
      query?: Record<string, string | number | boolean | null | undefined>;
      headers?: HeadersInit;
      body?: unknown;
      signal?: AbortSignal;
      timeoutMs?: number;
      skipAuthRefresh?: boolean;
    },
  ): Promise<Response> {
    // 已有请求触发了 token 刷新时，后续普通请求先等待刷新结束，避免带旧 token 并发撞 401
    if (this.refreshInflight && !options.skipAuthRefresh) {
      try {
        await this.refreshInflight;
      } catch {
        // 刷新失败由原刷新发起方触发 onSessionExpired / 抛错，这里放行让请求按正常流程或抛错处理
      }
    }

    const controller = new AbortController();
    let timedOut = false;
    const timer = globalThis.setTimeout(() => {
      timedOut = true;
      controller.abort(new Error("timeout"));
    }, options.timeoutMs ?? this.timeoutMs);

    const abort = () => controller.abort(options.signal?.reason);
    if (options.signal?.aborted) {
      abort();
    } else {
      options.signal?.addEventListener("abort", abort, { once: true });
    }

    const authHeaders = await this.getAuthHeaders?.();
    const headers = new Headers(this.headers);
    if (authHeaders) new Headers(authHeaders).forEach((v, k) => headers.set(k, v));
    if (options.headers) new Headers(options.headers).forEach((v, k) => headers.set(k, v));

    let body: BodyInit | undefined;
    if (options.body !== undefined) {
      if (isBodyInit(options.body)) {
        body = options.body;
      } else {
        if (!headers.has("Content-Type")) headers.set("Content-Type", "application/json");
        body = JSON.stringify(options.body);
      }
    }

    try {
      return await this.fetcher(buildUrl(this.baseUrl, path, options.query), {
        method,
        headers,
        body,
        signal: controller.signal,
      });
    } catch (error) {
      if (error instanceof HttpRequestError) throw error;
      if (controller.signal.aborted) {
        if (options.signal?.aborted) throw new HttpRequestError("Request Cancel", null);
        if (timedOut) throw new HttpTimeoutError("Request Timeout", null);
      }
      throw new HttpRequestError(error instanceof Error ? error.message : String(error), null);
    } finally {
      globalThis.clearTimeout(timer);
      options.signal?.removeEventListener("abort", abort);
    }
  }

  private async refreshOnce(): Promise<string | void> {
    if (!this.onRefreshToken) {
      throw new HttpUnauthorizedError("Ticket Error", null);
    }
    if (!this.refreshInflight) {
      this.refreshInflight = this.onRefreshToken()
        .catch((err) => {
          this.onSessionExpired?.();
          throw err;
        })
        .finally(() => {
          this.refreshInflight = null;
        });
    }
    return this.refreshInflight;
  }

  async call<TReq, TRes, TMethod extends HttpMethod>(
    ep: EndpointDef<TReq, TRes, TMethod>,
    params: TReq,
    retried = false,
  ): Promise<TRes> {
    const compiled = compileEndpointRequest(ep, params);
    const res = await this.sendOnce(compiled.path, compiled.method, compiled);

    const canRefresh =
      !retried
      && !ep.options?.skipAuthRefresh
      && Boolean(this.onRefreshToken);

    // 1. HTTP 401：可刷新则单次刷新并重试；不可刷新且非跳过刷新的接口，直接触发会话过期
    if (res.status === 401) {
      if (canRefresh) {
        await this.refreshOnce();
        return this.call(ep, params, true);
      }
      if (!ep.options?.skipAuthRefresh) {
        this.onSessionExpired?.();
      }
      return parseEndpointResponse(ep, res);
    }

    // 2. 正常响应解析；若业务层抛出 HttpUnauthorizedError（如 200 + code: 401）
    try {
      return await parseEndpointResponse(ep, res);
    } catch (err) {
      if (err instanceof HttpUnauthorizedError) {
        if (canRefresh) {
          await this.refreshOnce();
          return this.call(ep, params, true);
        }
        if (!ep.options?.skipAuthRefresh) {
          this.onSessionExpired?.();
        }
      }
      throw err;
    }
  }
}
