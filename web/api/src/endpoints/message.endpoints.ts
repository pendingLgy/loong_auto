import {defineEndpoint} from "../core";
import type {
  MessageListRequest,
  MessageListTreeRequest,
  MessagePageResponse,
} from "../types";

export const MESSAGE_ENDPOINTS = {
  list: defineEndpoint<MessageListRequest, MessagePageResponse>(
    "GET",
    "/api/cloud/common/api/messages",
  ),
  listTree: defineEndpoint<MessageListTreeRequest, MessagePageResponse>(
    "GET",
    "/api/cloud/session/{sessionId}/message/tree",
  ),
} as const;
