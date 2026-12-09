import {For, Show, createEffect, createSignal} from "solid-js";
import {Dialog} from "@kobalte/core/dialog";
import type {DirectoryEntry} from "@loong/web-api";

import {FolderIcon} from "../../assets/icons/FolderIcon";
import {useLocaleContext} from "../../context/LocaleContext";
import {useServerContext} from "../../context/ServerContext";
import {toErrorMessage} from "../../runtime/http_client_wrap";

export interface DirectoryBrowserDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSelect?: (path: string) => void;
}

const INDENT_CLASSES = ["pl-0", "pl-4", "pl-8", "pl-12", "pl-16", "pl-20"];

function indentClass(depth: number): string {
  return INDENT_CLASSES[Math.min(depth, INDENT_CLASSES.length - 1)] ?? "pl-20";
}

interface DirectoryNodeProps {
  entry: DirectoryEntry;
  depth: number;
  selectedPath: string;
  onSelect: (path: string) => void;
}

/** 单个可展开目录节点；首次展开时加载子目录。 */
function DirectoryNode(props: DirectoryNodeProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
  const [expanded, setExpanded] = createSignal(false);
  const [loaded, setLoaded] = createSignal(false);
  const [loading, setLoading] = createSignal(false);
  const [error, setError] = createSignal("");
  const [children, setChildren] = createSignal<DirectoryEntry[]>([]);

  const toggle = async () => {
    if (expanded()) {
      setExpanded(false);
      return;
    }
    if (loaded()) {
      setExpanded(true);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const listing = await serverApiClient().files.listDirectory({
        path: props.entry.path,
      });
      setChildren(listing.entries);
      setLoaded(true);
      setExpanded(true);
    } catch (reason) {
      setError(toErrorMessage(reason));
    } finally {
      setLoading(false);
    }
  };

  return (
    <li class="list-none">
      <div class={`flex min-w-0 items-center gap-0.5 rounded-lg ${indentClass(props.depth)}`}>
        <button
          type="button"
          onClick={() => void toggle()}
          disabled={loading()}
          aria-expanded={expanded() ? "true" : "false"}
          aria-label={expanded()
            ? t("files.browser.collapse", "收起目录")
            : t("files.browser.expand", "展开目录")}
          title={expanded()
            ? t("files.browser.collapse", "收起目录")
            : t("files.browser.expand", "展开目录")}
          class="grid h-6 w-5 shrink-0 place-items-center text-[10px] text-slate-400 outline-none transition hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:hover:text-slate-200"
        >
          {loading() ? "…" : expanded() ? "▾" : "▸"}
        </button>
        <button
          type="button"
          onClick={() => props.onSelect(props.entry.path)}
          class={`flex min-w-0 flex-1 items-center gap-2 rounded-md px-1.5 py-1.5 text-left outline-none transition ${
            props.selectedPath === props.entry.path
              ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-500/10 dark:text-indigo-300"
              : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
          }`}
        >
          <FolderIcon class="h-4 w-4 shrink-0 text-amber-500"/>
          <span class="min-w-0 flex-1 truncate text-[13px]">{props.entry.name}</span>
        </button>
      </div>

      <Show when={error()}>
        <p role="alert" class={`m-0 py-1 text-[11px] text-red-600 dark:text-red-400 ${indentClass(props.depth + 1)}`}>
          {error()}
        </p>
      </Show>

      <Show when={expanded()}>
        <ul class="m-0 grid list-none gap-0.5 p-0">
          <For each={children()}>
            {(child) => (
              <DirectoryNode
                entry={child}
                depth={props.depth + 1}
                selectedPath={props.selectedPath}
                onSelect={props.onSelect}
              />
            )}
          </For>
          <Show when={loaded() && children().length === 0}>
            <p class={`m-0 py-1 text-[11px] text-slate-400 ${indentClass(props.depth + 1)}`}>
              {t("files.browser.emptyFolder", "空目录")}
            </p>
          </Show>
        </ul>
      </Show>
    </li>
  );
}

/** 工作目录选择弹框：目录逐级展开，展开时按需加载子目录。 */
export function DirectoryBrowserDialog(props: DirectoryBrowserDialogProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
  const [roots, setRoots] = createSignal<DirectoryEntry[]>([]);
  const [selectedPath, setSelectedPath] = createSignal("");
  const [loading, setLoading] = createSignal(false);
  const [error, setError] = createSignal("");

  const loadRoots = async () => {
    setLoading(true);
    setError("");
    setSelectedPath("");
    setRoots([]);
    try {
      const listing = await serverApiClient().files.listDirectory({});
      setRoots(listing.entries);
    } catch (reason) {
      setError(toErrorMessage(reason));
    } finally {
      setLoading(false);
    }
  };

  createEffect(() => props.open, (open) => {
    if (open) void loadRoots();
  });

  const choose = () => {
    if (!selectedPath() || !props.onSelect) return;
    props.onSelect(selectedPath());
    props.onOpenChange(false);
  };

  return (
    <Dialog
      open={props.open}
      modal
      onOpenChange={(open) => {
        if (!open) props.onOpenChange(false);
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay class="fixed inset-0 z-[80] bg-slate-950/40 backdrop-blur-sm"/>
        <Dialog.Content
          class="fixed left-1/2 top-1/2 z-[80] flex max-h-[80vh] w-[calc(100%-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl outline-none dark:border-slate-700 dark:bg-slate-900"
        >
          <header class="flex items-center justify-between gap-3 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
            <Dialog.Title class="m-0 text-sm font-semibold text-slate-800 dark:text-slate-100">
              {t("files.browser.title", "选择工作目录")}
            </Dialog.Title>
            <Dialog.CloseButton
              aria-label={t("files.browser.close", "关闭目录浏览器")}
              title={t("files.browser.close", "关闭目录浏览器")}
              class="grid h-7 w-7 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            >
              ✕
            </Dialog.CloseButton>
          </header>

          <div class="min-h-0 flex-1 overflow-y-auto p-2">
            <Show when={loading()}>
              <p class="m-0 px-2 py-3 text-[12px] text-slate-400">
                {t("files.browser.loading", "加载中…")}
              </p>
            </Show>
            <Show when={error()}>
              <p role="alert" class="m-0 px-2 py-3 text-[12px] text-red-600 dark:text-red-400">
                {error()}
              </p>
            </Show>
            <Show when={!loading() && !error()}>
              <Show
                when={roots().length > 0}
                fallback={<p class="m-0 px-2 py-3 text-[12px] text-slate-400">
                  {t("files.browser.empty", "没有可浏览的目录")}
                </p>}
              >
                <ul class="m-0 grid list-none gap-0.5 p-0">
                  <For each={roots()}>
                    {(entry) => (
                      <DirectoryNode
                        entry={entry}
                        depth={0}
                        selectedPath={selectedPath()}
                        onSelect={setSelectedPath}
                      />
                    )}
                  </For>
                </ul>
              </Show>
            </Show>
          </div>

          <footer class="flex shrink-0 items-center justify-between gap-3 border-t border-slate-200 px-4 py-3 dark:border-slate-800">
            <span class="min-w-0 truncate text-[11px] text-slate-400" title={selectedPath()}>
              {selectedPath() || t("files.browser.selectHint", "点击目录选择")}
            </span>
            <div class="flex shrink-0 gap-2">
              <Dialog.CloseButton class="h-9 rounded-lg border border-slate-300 px-3 text-[13px] font-medium text-slate-700 outline-none transition hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800">
                {t("files.browser.cancel", "取消")}
              </Dialog.CloseButton>
              <Show when={props.onSelect}>
                <button
                  type="button"
                  onClick={choose}
                  disabled={!selectedPath() || loading()}
                  class="h-9 rounded-lg bg-indigo-500 px-4 text-[13px] font-medium text-white outline-none transition hover:bg-indigo-600 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {t("files.browser.selectCurrent", "选择当前目录")}
                </button>
              </Show>
            </div>
          </footer>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog>
  );
}
