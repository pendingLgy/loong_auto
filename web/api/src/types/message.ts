/** 消息（cloud `/api/messages`）相关类型。 */

export interface MessageResponse {
  id: string;
  tenant_id: string;
  user_id: string;
  session_id: string;
  model: string | null;
  message_id: string | null;
  parent_message_id: string | null;
  created: string | null;
  role: string | null;
  content: string | null;
  status: string | null;
  finish_reason: string | null;
  tool_calls: Array<Record<string, unknown>>;
  tool_call_messages: Array<Record<string, unknown>> | null;
  remote_tool_calls: Array<Record<string, unknown>> | null;
  tool_call_id: string | null;
}

export interface MessageListRequest {
  session_id: string;
  page?: number;
  page_size?: number;
}

export interface MessagePageResponse {
  total: number | null;
  page: number | null;
  page_size: number | null;
  rows: MessageResponse[];
}

/** 云端原始消息字段。 */
export interface RawMessageResponse {
  id?: unknown;
  tenant_id?: unknown;
  user_id?: unknown;
  session_id?: unknown;
  model?: unknown;
  message_id?: unknown;
  parent_message_id?: unknown;
  created?: unknown;
  role?: unknown;
  content?: unknown;
  status?: unknown;
  finish_reason?: unknown;
  tool_calls?: unknown;
  tool_call_messages?: unknown;
  remote_tool_calls?: unknown;
  tool_call_id?: unknown;
}

/** 云端原始分页字段。 */
export interface RawMessagePageResponse {
  total?: unknown;
  page?: unknown;
  page_size?: unknown;
  rows?: unknown;
}


/** 工具审批请求。 */
export interface ToolApprovalRequest {
  approved: boolean;
}

/** 工具审批执行后返回的 tool 消息。 */
export interface ToolApprovalResponse {
  id: string | null;
  role: string;
  status: string | null;
  content: string;
  tool_call_id: string | null;
}


/** 工具审批执行后返回的 tool 消息。 */
export interface ToolInfoResponse {
  id: string;
  tool_id: string;
  parent_message_id: string;
  session_id: string;
  tool_name: string;
  risk_reason: string;
  status: string;
  result_content: string;
}


/** 工具审批接口的原始 message 字段。 */
export interface RawToolApprovalMessageResponse {
  id?: unknown;
  role?: unknown;
  status?: unknown;
  content?: unknown;
  tool_call_id?: unknown;
}
