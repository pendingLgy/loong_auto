import {MessageResponse} from "./message.types";
import {EventLLMParamRequest} from "./event.types";



/** 工具审批请求。 */
export interface ToolApprovalRequest {
  approved: boolean;
  llm: EventLLMParamRequest;
}


/** 本地网关工具执行结果。 */
export interface ToolInfoResponse extends MessageResponse {
}
