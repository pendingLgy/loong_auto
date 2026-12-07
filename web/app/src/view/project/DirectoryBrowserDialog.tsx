import {For, Show, createEffect, createSignal} from "solid-js";
import {Dialog} from "@kobalte/core/dialog";
import type {FileEntry} from "@loong/web-api";

import {FolderIcon} from "../../assets/icons/FolderIcon";
import {FolderOpenIcon} from "../../assets/icons/FolderOpenIcon";
import {useLocaleContext} from "../../context/LocaleContext";
import {useServerContext} from "../../context/ServerContext";
import {toErrorMessage} from "../../runtime/http_client_wrap";
import type {ApiClient} from "../../runtime/http";

/** 单个目录节点；展开时按需查询子目录。 */
function DirectoryNode(props: {
  entry: FileEntry;
  depth: number;
  apiClient: () => ApiClient;
  onError: (message: string) => void;
  onSelect?: (path: string) => void;
}) {
  const {t} = useLocaleContext();
  const [node, setNode] = createSignal<FileEntry>(props.entry);
  const [expanded, setExpanded] = createSignal(false);
  const [loading, setLoading] = createSignal(false);

  const canExpand = () => node().type === "dir" || node().type === "symlink";
  const indentClass = () => {
    const classes = ["pl-2", "pl-5", "pl-8", "pl-11", "pl-14", "pl-20"];
    return classes[Math.min(props.depth, classes.length - 1)];
  };

  const toggle = async () => {
    if (!canExpand() || loading()) return;
    if (expanded()) {
      setExpanded(false);
      return;
    }

    if (node().children === null) {
      setLoading(true);
      try {
        const listing = await props.apiClient().files.listDirectory({
          path: node().path,
          depth: 3,
        });
        setNode((current) => ({...current, children: listing.entries}));
      } catch (reason) {
        props.onError(toErrorMessage(reason));
        return;
      } finally {
        setLoading(false);
      }
    }
    setExpanded(true);
  };

  return (
    <li class="min-w-0">
      <div class={`flex h-8 min-w-0 items-center rounded-md pr-1.5 ${indentClass()}`}>
        <button
          type="button"
          onClick={() => void toggle()}
          onDblClick={() => props.onSelect?.(node().path)}
          disabled={loading()}
          class="flex h-8 min-w-0 flex-1 items-center gap-1.5 rounded-md text-left text-[12px] text-slate-600 outline-none transition hover:bg-slate-100 focus-visible:bg-slate-100 disabled:opacity-60 dark:text-slate-300 dark:hover:bg-slate-800 dark:focus-visible:bg-slate-800"
          aria-expanded={canExpand() ? (expanded() ? "true" : "false") : undefined}
        >
          <span class="grid h-3 w-3 shrink-0 place-items-center text-[9px] text-slate-400">
            <Show when={canExpand()} fallback={<span aria-hidden="true"/>}>
              {loading() ? "…" : expanded() ? "▼" : "▶"}
            </Show>
          </span>
          <Show
            when={expanded()}
            fallback={<FolderIcon class="h-3.5 w-3.5 shrink-0 text-amber-500"/>}
          >
            <FolderOpenIcon class="h-3.5 w-3.5 shrink-0 text-amber-500"/>
          </Show>
          <span class="min-w-0 flex-1 truncate">{node().name}</span>
        </button>
        <Show when={props.onSelect}>
          <button
            type="button"
            onClick={() => props.onSelect?.(node().path)}
            class="ml-1 shrink-0 rounded px-1.5 py-1 text-[11px] text-indigo-600 outline-none hover:bg-indigo-50 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-indigo-300 dark:hover:bg-indigo-500/10"
          >
            {t("files.browser.select", "选择")}
          </button>
        </Show>
      </div>

      <Show when={expanded() && (node().children?.length ?? 0) > 0}>
        <ul class="m-0 list-none p-0">
          <For each={node().children ?? []}>
            {(child) => (
              <DirectoryNode
                entry={child}
                depth={props.depth + 1}
                apiClient={props.apiClient}
                onError={props.onError}
                onSelect={props.onSelect}
              />
            )}
          </For>
        </ul>
      </Show>
    </li>
  );
}

export interface DirectoryBrowserDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSelect?: (path: string) => void;
}

/** 本机目录浏览弹框。 */
export function DirectoryBrowserDialog(props: DirectoryBrowserDialogProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
  const [entries, setEntries] = createSignal<FileEntry[]>([]);
  const [loading, setLoading] = createSignal(false);
  const [error, setError] = createSignal("");

  const loadRoots = async () => {
    setLoading(true);
    setError("");
    try {
      const listing = await serverApiClient().files.listDirectory({depth: 3});
      setEntries(listing.entries);
    } catch (reason) {
      setEntries([]);
      setError(toErrorMessage(reason));
    } finally {
      setLoading(false);
    }
  };

  createEffect(() => props.open, (open) => {
    if (open) void loadRoots();
  });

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
              {t("files.browser.title", "浏览目录")}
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
                when={entries().length > 0}
                fallback={<p class="m-0 px-2 py-3 text-[12px] text-slate-400">
                  {t("files.browser.empty", "没有可浏览的目录")}
                </p>}
              >
                <ul class="m-0 list-none p-0">
                  <For each={entries()}>
                    {(entry) => (
                      <DirectoryNode
                        entry={entry}
                        depth={0}
                        apiClient={serverApiClient}
                        onError={setError}
                        onSelect={props.onSelect}
                      />
                    )}
                  </For>
                </ul>
              </Show>
            </Show>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog>
  );
}
