import {createEmitter} from "@solid-primitives/event-bus";

import {EVENT_NAMES} from "./names";

export interface ServerEventMap {
  [EVENT_NAMES.server.openConfig]: {};
}

/** 服务端配置弹窗的跨分支动作。 */
export const serverEvents = createEmitter<ServerEventMap>();
