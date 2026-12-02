import {createEmitter} from "@solid-primitives/event-bus";

import {EVENT_NAMES} from "./names";

/** 应用事件映射，按业务域扩展。 */
export interface AppEventMap {
  [EVENT_NAMES.workspace.refreshSessions]: {
    workspaceId: string;
  };
}

/** 应用级跨组件事件总线。 */
export const appEvents = createEmitter<AppEventMap>();

/** 请求刷新指定工作区下的会话列表。 */
export function emitRefreshWorkspaceSessions(workspaceId: string): void {
  if (!workspaceId) return;
  appEvents.emit(EVENT_NAMES.workspace.refreshSessions, {workspaceId});
}

export {EVENT_NAMES};
