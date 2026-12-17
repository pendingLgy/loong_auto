import {defineEndpoint} from "../core";
import type {
  WorkspaceCreateRequest,
  WorkspaceListRequest,
  WorkspacePageResponse,
  WorkspaceResponse,
  WorkspaceUpdateRequest,
} from "../types";

export const WORKSPACE_ENDPOINTS = {
  list: defineEndpoint<WorkspaceListRequest, WorkspacePageResponse>(
    "GET",
    "/api/cloud/common/api/workspace",
  ),
  create: defineEndpoint<{ body: WorkspaceCreateRequest }, WorkspaceResponse>(
    "POST",
    "/api/cloud/common/api/workspace",
  ),
  get: defineEndpoint<{ id: number | string }, WorkspaceResponse>(
    "GET",
    "/api/cloud/common/api/workspace/{id}",
  ),
  update: defineEndpoint<
    { id: number | string; body: WorkspaceUpdateRequest },
    WorkspaceResponse
  >(
    "PUT",
    "/api/cloud/common/api/workspace/{id}",
  ),
  remove: defineEndpoint<{ id: number | string }, void>(
    "DELETE",
    "/api/cloud/common/api/workspace/{id}",
  ),
} as const;
