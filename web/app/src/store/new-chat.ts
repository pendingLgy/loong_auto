import type {WorkspaceResponse} from "@loong/web-api";

let pendingWorkspace: WorkspaceResponse | null = null;

/** 记录即将打开的新对话默认工作区。 */
export function setPendingNewChatWorkspace(workspace: WorkspaceResponse): void {
  pendingWorkspace = workspace;
}

/** 取出并清除新对话默认工作区。 */
export function consumePendingNewChatWorkspace(): WorkspaceResponse | null {
  const workspace = pendingWorkspace;
  pendingWorkspace = null;
  return workspace;
}
