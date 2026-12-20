import {For, Show, createMemo, createSignal, onCleanup} from "solid-js";
import type {WebAutoCanvas, WebAutoEdge, WebAutoNode, WebAutoNodeAction} from "./types";

const NODE_WIDTH = 224;
const NODE_HEIGHT = 72;

export interface FlowCanvasProps {
  nodes: WebAutoNode[];
  edges: WebAutoEdge[];
  canvas: WebAutoCanvas;
  selectedId: string | null;
  pendingEdgeFrom: string | null;
  onSelect: (id: string) => void;
  onMove: (id: string, x: number, y: number) => void;
  onViewport: (viewport: NonNullable<WebAutoCanvas["viewport"]>) => void;
  onSetEdgeSource: (id: string | null) => void;
  onAddEdge: (from: string, to: string) => void;
  onCanvasClick: () => void;
}

function truncate(value: string, length: number): string {
  return value.length > length ? `${value.slice(0, length - 1)}…` : value;
}

function edgePath(source: {x: number; y: number}, target: {x: number; y: number}): string {
  const sx = source.x + NODE_WIDTH;
  const sy = source.y + NODE_HEIGHT / 2;
  const tx = target.x;
  const ty = target.y + NODE_HEIGHT / 2;
  const bend = Math.max(50, Math.abs(tx - sx) / 2);
  return `M ${sx} ${sy} C ${sx + bend} ${sy}, ${tx - bend} ${ty}, ${tx} ${ty}`;
}

export function FlowCanvas(props: FlowCanvasProps) {
  const [draggingId, setDraggingId] = createSignal<string | null>(null);
  const [panning, setPanning] = createSignal(false);
  let cleanupListeners: (() => void) | undefined;

  const viewport = () => props.canvas.viewport ?? {x: 0, y: 0, zoom: 1};
  const nodePoint = (node: WebAutoNode, index: number) => props.canvas.positions?.[node.id] ?? {
    x: 32 + (index % 3) * 270,
    y: 32 + Math.floor(index / 3) * 116,
  };
  const nodeItems = createMemo(() => props.nodes.map((node, index) => ({node, point: nodePoint(node, index)})));
  const pointById = (id: string) => nodeItems().find((item) => item.node.id === id || item.node.alias === id)?.point;

  const stopListeners = () => {
    cleanupListeners?.();
    cleanupListeners = undefined;
    setDraggingId(null);
    setPanning(false);
  };
  onCleanup(stopListeners);

  const startNodeDrag = (event: PointerEvent, node: WebAutoNode, index: number) => {
    if (event.button !== 0) return;
    event.stopPropagation();
    event.preventDefault();
    if (props.pendingEdgeFrom) {
      if (props.pendingEdgeFrom !== node.id) props.onAddEdge(props.pendingEdgeFrom, node.id);
      return;
    }
    props.onSelect(node.id);
    const start = {x: event.clientX, y: event.clientY};
    const origin = nodePoint(node, index);
    const zoom = viewport().zoom || 1;
    setDraggingId(node.id);
    const move = (moveEvent: PointerEvent) => {
      props.onMove(
        node.id,
        Math.round(origin.x + (moveEvent.clientX - start.x) / zoom),
        Math.round(origin.y + (moveEvent.clientY - start.y) / zoom),
      );
    };
    const end = () => stopListeners();
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    cleanupListeners = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
    };
  };

  const startPan = (event: PointerEvent) => {
    if (event.button !== 0) return;
    props.onCanvasClick();
    const start = {x: event.clientX, y: event.clientY};
    const origin = viewport();
    setPanning(true);
    const move = (moveEvent: PointerEvent) => {
      props.onViewport({
        ...origin,
        x: origin.x + moveEvent.clientX - start.x,
        y: origin.y + moveEvent.clientY - start.y,
      });
    };
    const end = () => stopListeners();
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    cleanupListeners = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
    };
  };

  const onWheel = (event: WheelEvent) => {
    event.preventDefault();
    const current = viewport();
    const zoom = Math.min(2.5, Math.max(0.4, current.zoom * (event.deltaY < 0 ? 1.1 : 0.9)));
    props.onViewport({...current, zoom});
  };

  return (
    <div class="overflow-hidden rounded-xl border border-slate-200 bg-slate-50/60 dark:border-slate-700 dark:bg-slate-950/40">
      <svg
        class={`h-[420px] w-full touch-none select-none ${panning() ? "cursor-grabbing" : "cursor-grab"}`}
        role="img"
        aria-label="Web 自动化流程画布"
        onPointerDown={startPan}
        onWheel={onWheel}
      >
        <defs>
          <pattern id="web-auto-grid" width="24" height="24" patternUnits="userSpaceOnUse">
            <path d="M 24 0 L 0 0 0 24" fill="none" stroke="currentColor" stroke-width="0.6" class="text-slate-200 dark:text-slate-800"/>
          </pattern>
          <marker id="web-auto-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 0 L 10 5 L 0 10 z" class="fill-slate-400 dark:fill-slate-500"/>
          </marker>
        </defs>
        <rect width="100%" height="100%" fill="url(#web-auto-grid)"/>
        <g transform={`translate(${viewport().x} ${viewport().y}) scale(${viewport().zoom})`}>
          <For each={props.edges}>{(edge) => {
            const source = () => pointById(edge.from);
            const target = () => pointById(edge.to);
            return (
              <Show when={source() && target()}>
                <path
                  d={edgePath(source()!, target()!)}
                  fill="none"
                  stroke-width="1.5"
                  stroke-dasharray={edge.kind === "fail" ? "5 4" : undefined}
                  class={`${edge.kind === "fail" ? "stroke-rose-400" : "stroke-slate-400 dark:stroke-slate-500"} marker-end`}
                  marker-end="url(#web-auto-arrow)"
                />
              </Show>
            );
          }}</For>

          <For each={nodeItems()}>{(item) => {
            const selected = () => props.selectedId === item.node.id;
            const pending = () => props.pendingEdgeFrom === item.node.id;
            const dragging = () => draggingId() === item.node.id;
            const terminal = () => item.node.action_id === "end_flow";
            return (
              <g
                class={`${dragging() ? "cursor-grabbing" : "cursor-grab"}`}
                onPointerDown={(event) => startNodeDrag(event, item.node, item.point ? nodeItems().findIndex((entry) => entry.node.id === item.node.id) : 0)}
              >
                <rect
                  x={item.point.x}
                  y={item.point.y}
                  width={NODE_WIDTH}
                  height={NODE_HEIGHT}
                  rx="12"
                  stroke-width={selected() || pending() ? "2" : "1"}
                  class={`transition-colors ${selected() || pending() ? "stroke-indigo-400" : terminal() ? "stroke-rose-300 dark:stroke-rose-500/50" : "stroke-slate-300 dark:stroke-slate-600"} ${item.node.enabled === false ? "fill-slate-100 dark:fill-slate-900" : terminal() ? "fill-rose-50 dark:fill-rose-950/30" : "fill-white dark:fill-slate-900"}`}
                />
                <circle
                  cx={item.point.x + 18}
                  cy={item.point.y + 18}
                  r="3"
                  class={item.node.enabled === false ? "fill-slate-300 dark:fill-slate-600" : "fill-emerald-500"}
                />
                <text
                  x={item.point.x + 30}
                  y={item.point.y + 22}
                  class="fill-slate-700 text-[11px] font-semibold dark:fill-slate-200"
                >
                  {truncate(item.node.alias?.trim() || item.node.name || item.node.id, 24)}
                </text>
                <text
                  x={item.point.x + 14}
                  y={item.point.y + 46}
                  class="fill-slate-400 text-[10px] dark:fill-slate-500"
                >
                  {truncate(
                    item.node.alias?.trim()
                      ? `${item.node.name} · ${item.node.id}`
                      : `${item.node.id} · ${item.node.action_id ?? item.node.kind}`,
                    31,
                  )}
                </text>
                <Show when={!terminal()}>
                  <circle
                    cx={item.point.x + NODE_WIDTH}
                    cy={item.point.y + NODE_HEIGHT / 2}
                    r="7"
                    class={`cursor-crosshair transition-colors ${pending() ? "fill-indigo-500" : "fill-white stroke-slate-400 dark:fill-slate-900 dark:stroke-slate-500"}`}
                    stroke-width={pending() ? "0" : "2"}
                    onPointerDown={(event) => {
                      event.stopPropagation();
                      event.preventDefault();
                      props.onSetEdgeSource(pending() ? null : item.node.id);
                    }}
                  />
                </Show>
                <circle cx={item.point.x} cy={item.point.y + NODE_HEIGHT / 2} r="4" class="fill-slate-300 dark:fill-slate-600"/>
              </g>
            );
          }}</For>

          <Show when={props.nodes.length === 0}>
            <text x="32" y="48" class="fill-slate-400 text-[12px] dark:fill-slate-500">
              还没有节点，请从上方动作库添加。
            </text>
          </Show>
        </g>
      </svg>
      <div class="flex items-center justify-between gap-2 border-t border-slate-200 px-2.5 py-1 text-[10px] text-slate-400 dark:border-slate-700 dark:text-slate-500">
        <span>拖动节点排列流程；点击右侧连接点，再点击目标节点创建连线</span>
        <span class="shrink-0">{Math.round(viewport().zoom * 100)}%</span>
      </div>
    </div>
  );
}
