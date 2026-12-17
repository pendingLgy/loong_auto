import {defineEndpoint} from "../core";
import type {AddMessageRequest} from "../types";

export const EVENT_ENDPOINTS = {
  subscribe: defineEndpoint<{ clientId: string; signal?: AbortSignal }, Response>(
    "GET",
    "/api/cloud/sse/subscribe",
    {rawResponse: true},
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
