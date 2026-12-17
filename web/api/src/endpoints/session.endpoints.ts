import {defineEndpoint} from "../core";
import type {
  SessionCreateRequest,
  SessionListRequest,
  SessionPageResponse,
  SessionResponse,
  SessionUpdateRequest,
} from "../types";

export const SESSION_ENDPOINTS = {
  list: defineEndpoint<SessionListRequest, SessionPageResponse>(
    "GET",
    "/api/cloud/common/api/sessions",
  ),
  create: defineEndpoint<{ body: SessionCreateRequest }, SessionResponse>(
    "POST",
    "/api/cloud/common/api/sessions",
  ),
  get: defineEndpoint<
    { sessionId: string; workspaceId: string | number },
    SessionResponse
  >(
    "GET",
    "/api/cloud/common/api/sessions/{sessionId}",
  ),
  update: defineEndpoint<
    { sessionId: string; body: SessionUpdateRequest },
    SessionResponse
  >(
    "PUT",
    "/api/cloud/common/api/sessions/{sessionId}",
  ),
} as const;
