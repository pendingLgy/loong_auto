import {createEmitter} from "@solid-primitives/event-bus";

import {EVENT_NAMES} from "./names";

export interface WorkspaceEventMap {
  [EVENT_NAMES.workspace.selected]: {workspaceId: string};
}

/** 工作区选择等跨分支动作。 */
export const workspaceEvents = createEmitter<WorkspaceEventMap>();
