import {Show, createSignal, onCleanup} from "solid-js";
import {Dialog} from "@kobalte/core/dialog";

import {useLocaleContext} from "../../../context/LocaleContext";

const IMAGE_MIME: Record<string, string> = {
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".gif": "image/gif",
  ".webp": "image/webp",
  ".bmp": "image/bmp",
  ".svg": "image/svg+xml",
};

export function isImageSuffix(suffix: string): boolean {
  return Boolean(IMAGE_MIME[suffix.toLowerCase()]);
}

export interface ImagePreviewProps {
  content: string;
  suffix: string;
  name?: string;
  truncated?: boolean;
}

/** 图片文件预览：后端以 base64 内容返回。 */
const MIN_SCALE = 0.25;
const MAX_SCALE = 5;
const ZOOM_STEP = 1.2;

function clampScale(value: number): number {
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, value));
}

export function ImagePreview(props: ImagePreviewProps) {
  const {t} = useLocaleContext();
  const [failed, setFailed] = createSignal(false);
  const [open, setOpen] = createSignal(false);
  const [scale, setScale] = createSignal(1);
  const [offset, setOffset] = createSignal({x: 0, y: 0});
  const [dragging, setDragging] = createSignal(false);
  let dragStart = {x: 0, y: 0, offsetX: 0, offsetY: 0};
  let removeDragListeners: (() => void) | undefined;
  const mime = () => IMAGE_MIME[props.suffix.toLowerCase()] ?? "image/png";
  const src = () => `data:${mime()};base64,${props.content}`;
  const filename = () => props.name ?? "image";

  const openPreview = () => {
    setScale(1);
    setOffset({x: 0, y: 0});
    setOpen(true);
  };

  const zoomIn = () => setScale((value) => clampScale(value * ZOOM_STEP));
  const zoomOut = () => setScale((value) => clampScale(value / ZOOM_STEP));

  const handleWheel = (event: WheelEvent) => {
    event.preventDefault();
    setScale((value) => clampScale(value * (event.deltaY < 0 ? ZOOM_STEP : 1 / ZOOM_STEP)));
  };

  const stopDrag = () => {
    removeDragListeners?.();
    removeDragListeners = undefined;
    setDragging(false);
  };

  const startDrag = (event: PointerEvent) => {
    if (event.button !== 0) return;
    event.preventDefault();
    stopDrag();
    dragStart = {
      x: event.clientX,
      y: event.clientY,
      offsetX: offset().x,
      offsetY: offset().y,
    };
    setDragging(true);

    const move = (moveEvent: PointerEvent) => {
      if (moveEvent.pointerId !== event.pointerId) return;
      setOffset({
        x: dragStart.offsetX + moveEvent.clientX - dragStart.x,
        y: dragStart.offsetY + moveEvent.clientY - dragStart.y,
      });
    };
    const end = (endEvent: PointerEvent) => {
      if (endEvent.pointerId !== event.pointerId) return;
      stopDrag();
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    removeDragListeners = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
    };
  };

  onCleanup(stopDrag);

  const saveAs = () => {
    const link = document.createElement("a");
    link.href = src();
    link.download = filename();
    link.click();
  };

  return (
    <>
      <div class="flex min-h-[240px] w-full items-center justify-center p-4">
        <Show
          when={!failed() && !props.truncated}
          fallback={
            <p class="m-0 text-[12px] text-red-500 dark:text-red-400">
              {props.truncated
                ? t("files.page.imageTooLarge", "图片过大，无法预览")
                : t("files.page.imageLoadFailed", "图片加载失败")}
            </p>
          }
        >
          <button
            type="button"
            onClick={openPreview}
            aria-label={t("files.page.openImagePreview", "打开图片预览")}
            title={t("files.page.openImagePreview", "打开图片预览")}
            class="cursor-zoom-in rounded-md outline-none focus-visible:ring-2 focus-visible:ring-indigo-500/40"
          >
            <img
              src={src()}
              alt={props.name ?? t("files.page.imagePreview", "图片预览")}
              onError={() => setFailed(true)}
              class="max-h-full max-w-full rounded-md object-contain shadow-sm"
            />
          </button>
        </Show>
      </div>

      <Dialog open={open()} modal onOpenChange={setOpen}>
        <Dialog.Portal>
          <Dialog.Overlay class="fixed inset-0 z-[80] bg-slate-950/70 backdrop-blur-sm"/>
          <Dialog.Content class="fixed left-1/2 top-1/2 z-[80] flex h-[92vh] w-[92vw] -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-xl border border-slate-700 bg-transparent shadow-2xl outline-none">
            <header class="flex shrink-0 items-center justify-between gap-3 border-b border-slate-700 px-4 py-3">
              <Dialog.Title class="m-0 truncate text-sm font-semibold text-slate-100">
                {props.name ?? t("files.page.imagePreview", "图片预览")}
              </Dialog.Title>
              <Dialog.CloseButton
                aria-label={t("files.page.closePreview", "关闭图片预览")}
                title={t("files.page.closePreview", "关闭图片预览")}
                class="grid h-7 w-7 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-slate-800 hover:text-slate-100 focus-visible:ring-2 focus-visible:ring-indigo-500/40"
              >
                ✕
              </Dialog.CloseButton>
            </header>

            <div
              class={`relative flex min-h-0 flex-1 touch-none select-none items-center justify-center overflow-hidden ${
                dragging() ? "cursor-grabbing" : "cursor-grab"
              }`}
              onWheel={handleWheel}
              onPointerDown={startDrag}
            >
              <img
                src={src()}
                alt={props.name ?? t("files.page.imagePreview", "图片预览")}
                draggable={false}
                class="max-h-full max-w-full origin-center rounded-md object-contain shadow-lg"
                style={{
                  transform: `translate(${offset().x}px, ${offset().y}px) scale(${scale()})`,
                }}
              />
            </div>

            <footer class="flex shrink-0 items-center justify-between gap-3 border-t border-slate-700 px-4 py-3">
              <div class="flex items-center gap-1">
                <button
                  type="button"
                  onClick={zoomOut}
                  disabled={scale() <= MIN_SCALE}
                  aria-label={t("files.page.zoomOut", "缩小图片")}
                  title={t("files.page.zoomOut", "缩小图片")}
                  class="grid h-8 w-8 place-items-center rounded-md text-slate-300 outline-none transition hover:bg-slate-800 disabled:opacity-40 focus-visible:ring-2 focus-visible:ring-indigo-500/40"
                >
                  −
                </button>
                <span class="w-14 text-center text-[12px] text-slate-300">
                  {Math.round(scale() * 100)}%
                </span>
                <button
                  type="button"
                  onClick={zoomIn}
                  disabled={scale() >= MAX_SCALE}
                  aria-label={t("files.page.zoomIn", "放大图片")}
                  title={t("files.page.zoomIn", "放大图片")}
                  class="grid h-8 w-8 place-items-center rounded-md text-slate-300 outline-none transition hover:bg-slate-800 disabled:opacity-40 focus-visible:ring-2 focus-visible:ring-indigo-500/40"
                >
                  +
                </button>
              </div>
              <button
                type="button"
                onClick={saveAs}
                class="inline-flex h-8 items-center rounded-md border border-slate-600 px-3 text-[12px] text-slate-200 outline-none transition hover:bg-slate-800 focus-visible:ring-2 focus-visible:ring-indigo-500/40"
              >
                {t("files.page.saveAs", "另存为")}
              </button>
            </footer>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog>
    </>
  );
}
