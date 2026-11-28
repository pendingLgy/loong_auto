import {type Accessor, createSignal,} from "solid-js";
import {createEventListener} from "@solid-primitives/event-listener";

import {type LayoutSettings, readLayout, saveLayout,} from "../store/layout";
import {createSimpleContext} from "./ContextHelper";

const MIN_LEFT_WIDTH = 200;
const MIN_CENTER_WIDTH = 480;
const MIN_RIGHT_WIDTH = 240;

export type ResizeSide = "left" | "right";

export interface LayoutContextValue {
  layoutSettings: Accessor<LayoutSettings>;
  setLeftWidthFunc: (width: number) => void;
  setRightWidthFunc: (width: number) => void;
  setLeftOpenFunc: (open: boolean) => void;
  setRightOpenFunc: (open: boolean) => void;
  startResizeFunc: (side: ResizeSide, event: PointerEvent) => void;
}


function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), Math.max(min, max));
}

const layoutCtx = createSimpleContext<LayoutContextValue>({
  name: "LayoutContext",
  gate: false,
  init: () => {
    const [layoutSettings, setLayoutSettings] = createSignal<LayoutSettings>(readLayout());
    const update = (next: LayoutSettings) => {
      setLayoutSettings(next);
      saveLayout(next);
    };
    const setLeftWidthFunc = (width: number) => update({...layoutSettings(), left_width: width});
    const setRightWidthFunc = (width: number) => update({...layoutSettings(), right_width: width});
    const setLeftOpenFunc = (open: boolean) => update({...layoutSettings(), left_open: open});
    const setRightOpenFunc = (open: boolean) => update({...layoutSettings(), right_open: open});


    const [drag, setDrag] = createSignal<{
      side: ResizeSide;
      startX: number;
      startWidth: number;
    } | null>(null);

    const startResizeFunc = (side: ResizeSide, event: PointerEvent) => {
      event.preventDefault();
      setDrag({
        side,
        startX: event.clientX,
        startWidth: side === "left" ? layoutSettings().left_width : layoutSettings().right_width,
      });
    };

    createEventListener(window, "pointermove", (event) => {
      const current = drag();
      if (!current) return;

      const delta = event.clientX - current.startX;
      if (current.side === "left") {
        const max = window.innerWidth - MIN_CENTER_WIDTH
          - (layoutSettings().right_open ? layoutSettings().right_width : 0) - 40;
        setLeftWidthFunc(clamp(current.startWidth + delta, MIN_LEFT_WIDTH, max));
      } else {
        const max = window.innerWidth - MIN_CENTER_WIDTH - layoutSettings().left_width - 40;
        setRightWidthFunc(clamp(current.startWidth - delta, MIN_RIGHT_WIDTH, max));
      }
    });

    createEventListener(window, "pointerup", () => setDrag(null));

    return {
      layoutSettings,
      setLeftWidthFunc,
      setRightWidthFunc,
      setLeftOpenFunc,
      setRightOpenFunc,
      startResizeFunc,
    }
  }
})

export const useLayoutContext = layoutCtx.use
export const LayoutProvider = layoutCtx.provider
