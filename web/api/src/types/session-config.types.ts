/** 会话配置（session_config 接口）的请求与响应类型。 */

export type WorkspaceMode = "read_only" | "workspace_write" | "full";

/** session_config 接口返回的会话配置。 */
export interface SessionConfigResponse {
  session_id: string;
  workspace_id: string;
  workspace_mode: WorkspaceMode;
  workspaces: string[];
  created_at: string | null;
  updated_at: string | null;
}

/** 创建或覆盖会话配置。 */
export interface SessionConfigSaveRequest {
  workspace_id: string | number;
  workspace_mode: WorkspaceMode;
  workspaces: string[];
}
