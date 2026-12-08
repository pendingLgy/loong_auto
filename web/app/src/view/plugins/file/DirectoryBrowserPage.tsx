import {For, Show, createEffect, createMemo, createSignal} from "solid-js";
import type {FileBrowserEntry, WorkspaceResponse} from "@loong/web-api";

import {useLocaleContext} from "../../../context/LocaleContext";
import {useServerContext} from "../../../context/ServerContext";
import {toErrorMessage} from "../../../runtime/http_client_wrap";
import {buildFileTreeData, FileTreeView} from "./FileTreeView";
import {emitOpenFile} from "../../../event-bus";

function pathLabel(path: string): string {
  const parts = path.split(/[\\/]/).filter(Boolean);
  return parts[parts.length - 1] ?? path;
}

export interface DirectoryBrowserPageProps {
  workspace: WorkspaceResponse;
}

/** 单个工作区的目录浏览页。 */
export function DirectoryBrowserPage(props: DirectoryBrowserPageProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
  const [paths, setPaths] = createSignal<string[]>([]);
  const [activePath, setActivePath] = createSignal("");
  const [entries, setEntries] = createSignal<FileBrowserEntry[]>([]);
  const treeData = createMemo(() => buildFileTreeData(entries(), activePath()));
  const [loading, setLoading] = createSignal(false);
  const [error, setError] = createSignal("");

  let loadToken = 0;

  const loadDirectory = async (path: string, token: number) => {
    setLoading(true);
    setError("");
    try {
      const listing = await serverApiClient().files.browseFiles({path});
      if (token !== loadToken) return;
      setEntries(listing.entries);
    } catch (reason) {
      if (token !== loadToken) return;
      setEntries([]);
      setError(toErrorMessage(reason));
    } finally {
      if (token === loadToken) setLoading(false);
    }
  };

  const loadWorkspace = async () => {
    const token = ++loadToken;
    const workspacePaths = props.workspace.path;
    setPaths(workspacePaths);
    const next = workspacePaths[0] ?? "";
    setActivePath(next);
    setEntries([]);
    setError("");
    if (!next) {
      setLoading(false);
      return;
    }
    await loadDirectory(next, token);
  };

  createEffect(
    () => props.workspace.id,
    () => {
      void loadWorkspace();
    },
  );

  const openFile = (entry: FileBrowserEntry) => {
    emitOpenFile(entry);
  };

  const selectPath = (path: string) => {
    if (path === activePath()) return;
    setActivePath(path);
    void loadDirectory(path, ++loadToken);
  };

  return (
    <div class="flex min-h-0 flex-1 flex-col">
      <Show when={paths().length > 1}>
        <div
          role="tablist"
          aria-label={t("files.page.workspaces", "工作区目录")}
          class="no-scrollbar flex shrink-0 gap-1 overflow-x-auto border-b border-slate-200 px-2 py-1.5 dark:border-slate-800"
        >
          <For each={paths()}>
            {(path) => (
              <button
                type="button"
                role="tab"
                aria-selected={activePath() === path ? "true" : "false"}
                title={path}
                onClick={() => selectPath(path)}
                class={`shrink-0 rounded-md px-2 py-1 text-[11px] outline-none transition ${
                  activePath() === path
                    ? "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300"
                    : "text-slate-500 hover:bg-slate-100 hover:text-slate-700 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                }`}
              >
                {pathLabel(path)}
              </button>
            )}
          </For>
        </div>
      </Show>

      <div class="relative min-h-0 flex-1">
      <div class="absolute right-2 top-2 z-10 flex items-center gap-0.5">
        <button
          type="button"
          onClick={() => {
            if (activePath()) void loadDirectory(activePath(), ++loadToken);
          }}
          disabled={loading() || !activePath()}
          aria-label={t("files.page.refresh", "刷新目录")}
          title={t("files.page.refresh", "刷新目录")}
          class="rounded px-1.5 py-1 text-[11px] text-slate-500 outline-none transition hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 disabled:opacity-50 dark:text-slate-400 dark:hover:text-slate-200"
        >
          {loading() ? "…" : t("files.page.refresh", "刷新")}
        </button>
      </div>

      <div class="h-full min-h-0 overflow-y-auto px-1">
        <Show when={paths().length === 0 && !loading() && !error()}>
          <p class="m-0 px-2 py-2 text-[12px] text-slate-400 dark:text-slate-500">
            {t("files.page.noWorkspace", "当前会话未配置工作区")}
          </p>
        </Show>
        <Show when={error()}>
          <p role="alert" class="m-0 px-2 py-2 text-[12px] text-red-600 dark:text-red-400">
            {error()}
          </p>
        </Show>
        <Show when={!error()}>
          <FileTreeView data={treeData()} onOpenFile={openFile} />
        </Show>
      </div>
      </div>
    </div>
  );
}
