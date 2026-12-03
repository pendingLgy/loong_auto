import { defineEndpoint } from "../core";
import {ToolApprovalResponse, ToolApprovalRequest, ToolInfoResponse} from "../types";

export const TOOL_ENDPOINTS = {
  approve: defineEndpoint<
    {sessionId: string; toolId: string; request: ToolApprovalRequest},
    ToolApprovalResponse
  >(
    "POST",
    "/api/tools/{sessionId}/approved/{toolId}",
  ),
  results: defineEndpoint<
    {sessionId: string; parent_message_id: string},
    ToolInfoResponse[]
  >(
    "GET",
    "/api/tools/{sessionId}/results",
  ),
} as const;

/** 工具审批接口。 */
export interface ToolsApi {
  approve: typeof TOOL_ENDPOINTS.approve;
  results: typeof TOOL_ENDPOINTS.results;
}
