import { defineEndpoint } from "../core";
import type {
  BrowseFilesRequest,
  FileBrowserListing,
  FileContent,
  ReadFileRequest,
} from "../types";

export const FILE_ENDPOINTS = {
  browseFiles: defineEndpoint<BrowseFilesRequest, FileBrowserListing>(
    "GET",
    "/api/files/browse",
  ),
  readFile: defineEndpoint<ReadFileRequest, FileContent>(
    "GET",
    "/api/files/content",
  ),
} as const;

/** 本机目录文件浏览接口。 */
export interface FileApi {
  browseFiles: typeof FILE_ENDPOINTS.browseFiles;
  readFile: typeof FILE_ENDPOINTS.readFile;
}
