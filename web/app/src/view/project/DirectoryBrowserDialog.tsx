import {Show, createEffect, createMemo, createSignal} from "solid-js";
import {Dialog} from "@kobalte/core/dialog";
import type {FileBrowserEntry} from "@loong/web-api";

import {useLocaleContext} from "../../context/LocaleContext";
import {useServerContext} from "../../context/ServerContext";
import {toErrorMessage} from "../../runtime/http_client_wrap";
import {buildFileTreeData, FileTreeView} from "../plugins/file/FileTreeView";
export interface DirectoryBrowserDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSelect?: (path: string) => void;
}

/** 本机目录浏览弹框。 */
export function DirectoryBrowserDialog(props: DirectoryBrowserDialogProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
  const [entries, setEntries] = createSignal<FileBrowserEntry[]>([]);
  const treeData = createMemo(() => buildFileTreeData(entries(), ""));
  const [loading, setLoading] = createSignal(false);
  const [error, setError] = createSignal("");

  const loadRoots = async () => {
    setLoading(true);
    setError("");
    try {
      const listing = await serverApiClient().files.browseFiles({});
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
                <FileTreeView
                  data={treeData()}
                  onSelect={props.onSelect}
                />
              </Show>
            </Show>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog>
  );
}
