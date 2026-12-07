/** PC 文件浏览接口类型。 */

export type FileEntryType = "dir" | "symlink";

export interface FileEntry {
  name: string;
  path: string;
  type: FileEntryType;
  modified_at: string | null;
  children: FileEntry[] | null;
}

export interface DirectoryListing {
  path: string;
  entries: FileEntry[];
  depth: number;
  truncated: boolean;
}

export interface ListDirectoryRequest {
  /** 目录绝对路径；为空时返回盘符/根目录。 */
  path?: string;
  /** 展开层级，默认 3。 */
  depth?: number;
  /** 每级最多目录数，默认 200。 */
  max_entries?: number;
}
