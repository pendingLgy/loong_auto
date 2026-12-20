import {defineEndpoint} from "../core";
import type {
  DeletePluginDataResponse,
  LoadPluginDataRequest,
  PluginListResponse,
  SavePluginDataRequest,
  SavePluginDataResponse,
} from "../types";

export const PLUGIN_ENDPOINTS = {
  list: defineEndpoint<{workspace_path?: string}, PluginListResponse>(
    "GET",
    "/api/plugins",
  ),
  save: defineEndpoint<{body: SavePluginDataRequest}, SavePluginDataResponse>(
    "POST",
    "/api/plugins/save",
  ),
  load: defineEndpoint<LoadPluginDataRequest, Record<string, unknown>>(
    "GET",
    "/api/plugins/{plugin_id}",
  ),
  remove: defineEndpoint<
    {plugin_id: string; query?: {workspace_path?: string}},
    DeletePluginDataResponse
  >(
    "DELETE",
    "/api/plugins/{plugin_id}",
  ),
} as const;
