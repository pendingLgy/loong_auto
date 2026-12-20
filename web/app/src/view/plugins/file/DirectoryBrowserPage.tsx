import {Show, createEffect, createMemo, createSignal} from "solid-js";
import type {FileBrowserEntry, WorkspaceResponse} from "@loong/web-api";

import {useLocaleContext} from "../../../context/LocaleContext";
import {useServerContext} from "../../../context/ServerContext";
import {buildFileTreeData, FileTreeView} from "./FileTreeView";
import {emitOpenFile} from "../../../event-bus";
import {toErrorMessage} from "../../../runtime/http/http-client";

function normalizeKey(path: string): string {
  return path.replace(/\\/g, "/").replace(/\/+$/, "");
}

export interface DirectoryBrowserPageProps {
  workspace: WorkspaceResponse;
}

/** 单个工作区的目录浏览页（无缓存，按需实时拉取子目录）。 */
export function DirectoryBrowserPage(props: DirectoryBrowserPageProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();

  const [paths, setPaths] = createSignal<string[]>([]);
  const [activePath, setActivePath] = createSignal("");
  const [entries, setEntries] = createSignal<FileBrowserEntry[]>([]);
  const [loadingDirs, setLoadingDirs] = createSignal<Set<string>>(new Set());
  const [loading, setLoading] = createSignal(false);
  const [error, setError] = createSignal("");

  const treeData = createMemo(() =>
    buildFileTreeData(entries(), activePath(), loadingDirs()),
  );

  let loadToken = 0;

  const setDirLoading = (dirKey: string, isLoading: boolean) => {
    setLoadingDirs((prev) => {
      const next = new Set(prev);
      if (isLoading) next.add(dirKey);
      else next.delete(dirKey);
      return next;
    });
  };

  const loadDirectory = async (path: string, token: number) => {
    setLoading(true);
    setError("");
    try {
      const listing = await serverApiClient.files.browseFiles({path});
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

  const loadSubdirectory = async (entry: FileBrowserEntry, token: number) => {
    const dirKey = normalizeKey(entry.path);
    if (!dirKey || loadingDirs().has(dirKey)) return;

    setDirLoading(dirKey, true);
    try {
      const listing = await serverApiClient.files.browseFiles({path: entry.path});
      if (token !== loadToken) return;

      setEntries((prev) => {
        const next = new Map<string, FileBrowserEntry>();
        const walk = (list: FileBrowserEntry[]) => {
          for (const item of list) {
            const key = normalizeKey(item.path);
            if (key === dirKey) {
              next.set(key, {...item, children: listing.entries});
            } else {
              next.set(key, item);
            }
            if (item.children?.length) walk(item.children);
          }
        };
        walk(prev);
        if (!next.has(dirKey)) {
          next.set(dirKey, {...entry, children: listing.entries});
        }
        for (const child of listing.entries) {
          next.set(normalizeKey(child.path), child);
        }
        return Array.from(next.values());
      });
    } finally {
      setDirLoading(dirKey, false);
    }
  };

  const loadWorkspace = async () => {
    const token = ++loadToken;
    const workspacePaths = props.workspace.path;
    const next = workspacePaths[0] ?? "";

    setPaths(workspacePaths);
    setActivePath(next);
    setEntries([]);
    setLoadingDirs(new Set<string>());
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

  const handleSelectDir = (entry: FileBrowserEntry) => {
    void loadSubdirectory(entry, loadToken);
  };

  const openFile = (entry: FileBrowserEntry) => {
    emitOpenFile(entry);
  };

  return (
    <div class="flex min-h-0 flex-1 flex-col">
      <div class="relative min-h-0 flex-1">
        <div class="absolute right-2 top-2 z-10 flex items-center gap-0.5">
          <button
            type="button"
            onClick={() => {
              if (activePath()) {
                setLoadingDirs(new Set<string>());
                void loadDirectory(activePath(), ++loadToken);
              }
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
            <FileTreeView
              data={treeData()}
              onSelectDir={handleSelectDir}
              onOpenFile={openFile}
            />
          </Show>
        </div>
      </div>
    </div>
  );
}
