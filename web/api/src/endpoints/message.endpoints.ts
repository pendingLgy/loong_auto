import {defineEndpoint} from "../core";
import type {MessageListRequest, MessagePageResponse} from "../types";

export const MESSAGE_ENDPOINTS = {
  list: defineEndpoint<MessageListRequest, MessagePageResponse>(
    "GET",
    "/api/cloud/common/api/messages",
  ),
} as const;

