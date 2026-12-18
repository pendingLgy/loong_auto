import {createEmitter} from "@solid-primitives/event-bus";
import type {FileBrowserEntry, WorkspaceResponse} from "@loong/web-api";

import {EVENT_NAMES} from "./names";

/** 应用事件映射，按业务域扩展。 */
export interface AppEventMap {
  [EVENT_NAMES.workspace.refreshSessions]: {
    workspaceId: string;
  };
  [EVENT_NAMES.workspace.createChat]: {
    workspace: WorkspaceResponse | null;
  };
  [EVENT_NAMES.auth.logout]: Record<string, never>;
  [EVENT_NAMES.auth.exitClient]: Record<string, never>;
  [EVENT_NAMES.plugins.openDirectoryBrowser]: {
    workspace: WorkspaceResponse;
  };
  [EVENT_NAMES.plugins.openFile]: {
    file: FileBrowserEntry;
  };
}

/** 应用级跨组件事件总线。 */
export const appEvents = createEmitter<AppEventMap>();

/** 请求刷新指定工作区下的会话列表。 */
export function emitRefreshWorkspaceSessions(workspaceId: string): void {
  if (!workspaceId) return;
  appEvents.emit(EVENT_NAMES.workspace.refreshSessions, {workspaceId});
}

export function emitWorkspaceCreateChat(workspace: WorkspaceResponse | null): void {
  appEvents.emit(EVENT_NAMES.workspace.createChat, {workspace});
}


/** 打开工作区目录浏览插件。 */
/** 通知所有上下文清理用户退出后的状态。 */
export function emitLogout(): void {
  appEvents.emit(EVENT_NAMES.auth.logout, {});
}

/** 通知所有上下文清理退出客户端后的状态。 */
export function emitExitClient(): void {
  appEvents.emit(EVENT_NAMES.auth.exitClient, {});
}

export function emitOpenDirectoryBrowser(workspace: WorkspaceResponse): void {
  appEvents.emit(EVENT_NAMES.plugins.openDirectoryBrowser, {workspace});
}

/** 在文件插件中打开文件标签。 */
export function emitOpenFile(file: FileBrowserEntry): void {
  appEvents.emit(EVENT_NAMES.plugins.openFile, {file});
}

export {EVENT_NAMES};
