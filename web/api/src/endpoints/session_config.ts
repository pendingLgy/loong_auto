import { defineEndpoint } from "../core";
import type {
  SessionConfigResponse,
  SessionConfigSaveRequest,
  SessionConfigUpdateRequest,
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
  update: defineEndpoint<
    {sessionId: string; request: SessionConfigUpdateRequest},
    SessionConfigResponse
  >(
    "PATCH",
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
  update: typeof SESSION_CONFIG_ENDPOINTS.update;
  remove: typeof SESSION_CONFIG_ENDPOINTS.remove;
}
