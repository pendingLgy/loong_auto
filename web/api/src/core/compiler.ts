import type {EndpointDef, HttpMethod} from "./endpoint";
import {HttpRequestError, HttpUnauthorizedError, ResponseBody} from "./errors";

type EndpointInputShape = {
  query?: Record<string, string | number | boolean | null | undefined>;
  body?: unknown;
  signal?: AbortSignal;
};

export interface CompiledRequest {
  method: HttpMethod;
  path: string;
  query: Record<string, string | number | boolean | null | undefined>;
  body: unknown;
  signal?: AbortSignal;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function tryParseJsonObject(text: string): ResponseBody | null {
  try {
    const parsed: unknown = JSON.parse(text);
    if (!isPlainObject(parsed)) {
      return null;
    }
    return parsed as ResponseBody;
  } catch {
    return null;
  }
}

export function compileEndpointRequest<TReq, TRes, TMethod extends HttpMethod>(
  ep: EndpointDef<TReq, TRes, TMethod>,
  params: TReq,
): CompiledRequest {
  const raw = (params ?? {}) as Record<string, unknown> & EndpointInputShape;

  // 1. RESTful 路径参数插值（如 /session/{sessionId}/message）
  const pathKeys = new Set<string>();
  const path = ep.path.replace(/\{(\w+)\}/g, (_, key: string) => {
    pathKeys.add(key);
    const val = raw[key];
    if (val === undefined || val === null || val === "") {
      throw new HttpRequestError(`param error: ${key}`, null);
    }
    return encodeURIComponent(String(val));
  });

  // 2. GET 的 query 参数
  const query: CompiledRequest["query"] = {
    ...(raw.query ?? {}),
  };
  if (ep.method === "GET") {
    for (const [k, v] of Object.entries(raw)) {
      if (!pathKeys.has(k) && k !== "query" && k !== "body" && k !== "signal") {
        query[k] = v as CompiledRequest["query"][string];
      }
    }
  }

  // 3. 非 GET 的 body 参数
  let body: unknown;
  if (ep.method !== "GET") {
    if (raw.body !== undefined) {
      body = raw.body;
    } else if (isPlainObject(raw)) {
      const rest: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(raw)) {
        if (!pathKeys.has(k) && k !== "query" && k !== "body" && k !== "signal") {
          rest[k] = v;
        }
      }
      body = Object.keys(rest).length > 0 ? rest : undefined;
    }
  }

  return {
    method: ep.method,
    path,
    query,
    body,
    signal: raw.signal,
  };
}

export async function parseEndpointResponse<TReq, TRes, TMethod extends HttpMethod>(
  ep: EndpointDef<TReq, TRes, TMethod>,
  response: Response,
): Promise<TRes> {
  if (!response.ok) {

    let errorDetail = `${response.status} ${response.statusText}`;
    let data: ResponseBody | null = null;

    try {
      const text = await response.text();
      if (text.trim()) {
        const jsonObj = tryParseJsonObject(text);
        if (jsonObj) {
          data = jsonObj;
        } else {
          errorDetail = text;
        }
      }
    } catch {
      // 忽略读取错误体失败，保留默认 errorDetail
    }
    throw new HttpRequestError(errorDetail, data, response.status);


  }

  if (ep.options?.rawResponse) {
    return response as unknown as TRes;
  }

  if (response.status === 204) {
    return undefined as TRes;
  }

  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    const body = await response.json();
    if (body && typeof body === "object" && "code" in body) {
      const envelope = body as ResponseBody;
      if (envelope.code === 401) {
        throw new HttpUnauthorizedError(envelope.msg ?? "Ticket expired", body);
      }
      if (envelope.code !== 200) {
        const msg = envelope.msg ?? "Request fail"
        const status = envelope.code || 500
        throw new HttpRequestError(msg, envelope, status);
      }
      // PageResponse 的 rows/total/page/page_size 在顶层，不放在 data 中。
      if (
        "rows" in body
        || "total" in body
        || "page" in body
        || "page_size" in body
      ) {
        return body as TRes;
      }
      return envelope.data as TRes;
    }
    return body as TRes;
  }

  return response as unknown as TRes;
}
