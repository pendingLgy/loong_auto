export type HttpMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export interface EndpointOptions {
  /** 标记返回原生 Response（如 SSE 流式接口），跳过 JSON 自动解析 */
  rawResponse?: boolean;
  /** 是否跳过 401 自动刷新（如 refreshToken 接口自身） */
  skipAuthRefresh?: boolean;
}

export interface EndpointDef<
  TReq = unknown,
  TRes = unknown,
  TMethod extends HttpMethod = HttpMethod,
> {
  readonly method: TMethod;
  readonly path: string;
  readonly options?: EndpointOptions;
  readonly __req?: TReq;
  readonly __res?: TRes;
}

export function defineEndpoint<
  TReq,
  TRes,
  TMethod extends HttpMethod = HttpMethod,
>(
  method: TMethod,
  path: string,
  options?: EndpointOptions,
): EndpointDef<TReq, TRes, TMethod> {
  return {method, path, options};
}

export type EndpointMethod<T> = T extends EndpointDef<any, any, infer M> ? M : never;
export type EndpointParams<T> = T extends EndpointDef<infer Req, any, any> ? Req : never;
export type EndpointResponse<T> = T extends EndpointDef<any, infer Res, any> ? Res : never;
