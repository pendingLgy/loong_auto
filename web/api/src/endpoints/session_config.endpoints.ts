import {defineEndpoint} from "../core";
import type {SessionConfigResponse, SessionConfigSaveRequest,} from "../types";

export const SESSION_CONFIG_ENDPOINTS = {
  get: defineEndpoint<{ sessionId: string }, SessionConfigResponse>(
    "GET",
    "/api/session-configs/{sessionId}",
  ),
  save: defineEndpoint<
    { sessionId: string; body: SessionConfigSaveRequest },
    SessionConfigResponse
  >(
    "PUT",
    "/api/session-configs/{sessionId}",
  ),
  remove: defineEndpoint<{ sessionId: string }, void>(
    "DELETE",
    "/api/session-configs/{sessionId}",
  ),
} as const;

