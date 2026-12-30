import {defineEndpoint} from "../core";
import type {AddMessageRequest} from "../types";

export const EVENT_ENDPOINTS = {
  subscribe: defineEndpoint<{signal?: AbortSignal }, Response>(
    "GET",
    "/api/cloud/sse/subscribe",
  ),
  stop: defineEndpoint<{sessionId:string}, Response>(
    "POST",
    "/api/cloud/sse/{sessionId}/stop",
  ),
  submit: defineEndpoint<
    { sessionId: string; body: AddMessageRequest },
    void
  >("POST", "/api/cloud/session/{sessionId}/message"),
  retry: defineEndpoint<
    { sessionId: string; body: AddMessageRequest },
    void
  >("POST", "/api/cloud/session/{sessionId}/message/retry"),
} as const;
