import {MessageResponse} from "./message.types";

export type ToolCallStatus = "success" | "fail";


/** 工具审批请求。 */
export interface ToolApprovalRequest {
  approved: boolean;
}


/** 本地网关工具执行结果。 */
export interface ToolInfoResponse extends MessageResponse {
  tool_call_status?: ToolCallStatus | null;
}

