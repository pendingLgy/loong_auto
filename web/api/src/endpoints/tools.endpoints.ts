import {defineEndpoint} from "../core";
import {ToolApprovalRequest, ToolInfoResponse} from "../types";

export const TOOL_ENDPOINTS = {
  approve: defineEndpoint<
    { sessionId: string; toolId: string; body: ToolApprovalRequest },
    ToolInfoResponse
  >(
    "POST",
    "/api/tools/{sessionId}/approved/{toolId}",
  ),
  results: defineEndpoint<
    { sessionId: string; parent_message_id: string },
    ToolInfoResponse[]
  >(
    "GET",
    "/api/tools/{sessionId}/results",
  ),
} as const;
