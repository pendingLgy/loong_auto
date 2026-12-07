import { defineEndpoint } from "../core";
import type {
  SessionConfigResponse,
  SessionConfigSaveRequest,
} from "../types";

export const SESSION_CONFIG_ENDPOINTS = {
  get: defineEndpoint<{sessionId: string}, SessionConfigResponse>(
    "GET",
    "/api/session-configs/{sessionId}",
  ),
  save: defineEndpoint<
    {sessionId: string; request: SessionConfigSaveRequest},
    SessionConfigResponse
  >(
    "PUT",
    "/api/session-configs/{sessionId}",
  ),
  remove: defineEndpoint<{sessionId: string}, void>(
    "DELETE",
    "/api/session-configs/{sessionId}",
  ),
} as const;

/** 会话配置接口。 */
export interface SessionConfigApi {
  get: typeof SESSION_CONFIG_ENDPOINTS.get;
  save: typeof SESSION_CONFIG_ENDPOINTS.save;
  remove: typeof SESSION_CONFIG_ENDPOINTS.remove;
}
