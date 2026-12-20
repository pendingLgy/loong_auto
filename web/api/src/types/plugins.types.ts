/** 本地插件数据保存接口类型。 */

export interface SavePluginDataRequest {
  plugin_id: string;
  /** 工作目录路径；不传时由本地网关使用默认工作目录。 */
  workspace_path?: string;
  /** 完整插件项目数据。 */
  data: Record<string, unknown>;
}

export interface SavePluginDataResponse {
  plugin_id: string;
  workspace_path: string;
  plugin_path: string;
  files: string[];
  saved_at: string;
}

export interface DeletePluginDataResponse {
  plugin_id: string;
  workspace_path: string;
  plugin_path: string;
  deleted: boolean;
}

export interface PluginListResponse {
  workspace_path: string;
  plugins: Record<string, unknown>[];
}

export interface LoadPluginDataRequest {
  plugin_id: string;
  workspace_path?: string;
}
