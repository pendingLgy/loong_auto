import {defineEndpoint} from "../core";
import type {
  BrowseFilesRequest,
  DirectoryListing,
  FileBrowserListing,
  FileContent,
  ListDirectoryRequest,
  ReadFileRequest,
} from "../types";

export const FILE_ENDPOINTS = {
  listDirectory: defineEndpoint<ListDirectoryRequest, DirectoryListing>(
    "GET",
    "/api/files",
  ),
  browseFiles: defineEndpoint<BrowseFilesRequest, FileBrowserListing>(
    "GET",
    "/api/files/browse",
  ),
  readFile: defineEndpoint<ReadFileRequest, FileContent>(
    "GET",
    "/api/files/content",
  ),
} as const;

