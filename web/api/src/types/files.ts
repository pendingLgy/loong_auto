/** PC 文件浏览接口类型。 */

export type FileBrowserEntryType = "file" | "dir" | "symlink" | "other";

export interface FileBrowserEntry {
  name: string;
  path: string;
  type: FileBrowserEntryType;
  size: number | null;
  modified_at: string | null;
  children: FileBrowserEntry[] | null;
}

export interface FileBrowserListing {
  path: string;
  entries: FileBrowserEntry[];
  depth: number;
  truncated: boolean;
}

export interface BrowseFilesRequest {
  /** 目录绝对路径；为空时返回盘符/根目录。 */
  path?: string;
  /** 展开层级；不传时递归全部目录。 */
  depth?: number;
  /** 每级最多条目数，默认 200。 */
  max_entries?: number;
}


export interface FileContent {
  path: string;
  suffix: string;
  content: string;
  language: string;
  size: number;
  truncated: boolean;
}

export interface ReadFileRequest {
  /** 文件绝对路径。 */
  path: string;
  /** 最多读取字节数，默认 500000。 */
  max_bytes?: number;
}


export interface DirectoryEntry {
  name: string;
  path: string;
  type: "dir" | "symlink";
  modified_at: string | null;
}

export interface DirectoryListing {
  path: string;
  parent: string | null;
  entries: DirectoryEntry[];
  depth: number;
  truncated: boolean;
}

export interface ListDirectoryRequest {
  /** 目录绝对路径；为空时返回盘符/根目录。 */
  path?: string;
  /** 最多返回目录数。 */
  max_entries?: number;
}
