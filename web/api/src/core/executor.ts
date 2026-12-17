import type { EndpointDef, EndpointParams, EndpointResponse, HttpMethod } from "./endpoint";

/** 统一的端点执行器接口：屏蔽底层究竟使用哪个 HTTP 客户端 */
export interface EndpointExecutor {
  execute<TReq, TRes, TMethod extends HttpMethod>(
    ep: EndpointDef<TReq, TRes, TMethod>,
    params: TReq,
  ): Promise<TRes>;
}

/** 自动从 Endpoint 集合派生客户端方法签名，无需手写重复的 XxxApi 接口 */
export type BoundEndpoints<TEndpoints extends Record<string, EndpointDef<any, any, any>>> = {
  [K in keyof TEndpoints]: (
    params: EndpointParams<TEndpoints[K]>,
  ) => Promise<EndpointResponse<TEndpoints[K]>>;
};

export function bindEndpoints<
  TEndpoints extends Record<string, EndpointDef<any, any, any>>,
>(executor: EndpointExecutor, endpoints: TEndpoints): BoundEndpoints<TEndpoints> {
  const bound = {} as BoundEndpoints<TEndpoints>;
  for (const key of Object.keys(endpoints) as Array<keyof TEndpoints>) {
    const ep = endpoints[key];
    bound[key] = ((params: EndpointParams<typeof ep>) =>
      executor.execute(ep, params)) as BoundEndpoints<TEndpoints>[typeof key];
  }
  return bound;
}
