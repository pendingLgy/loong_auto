import { defineEndpoint } from "../core";
import type { DirectoryListing, ListDirectoryRequest } from "../types";

export const FILE_ENDPOINTS = {
  listDirectory: defineEndpoint<ListDirectoryRequest, DirectoryListing>(
    "GET",
    "/api/files",
  ),
} as const;

/** 本机目录浏览接口。 */
export interface FileApi {
  listDirectory: typeof FILE_ENDPOINTS.listDirectory;
}
