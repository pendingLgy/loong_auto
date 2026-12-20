import {createEffect, createSignal, onCleanup} from "solid-js";
import {FileTree} from "@pierre/trees";
import type {FileBrowserEntry} from "@loong/web-api";

import {useGlobalContext} from "../../../context/GlobalContext";

export interface FileTreeData {
  paths: string[];
  entries: Map<string, FileBrowserEntry>;
  loadingDirs: Set<string>;
}

function normalizePath(path: string): string {
  return path.replace(/\\/g, "/");
}

function toRelativeTreePath(entryPath: string, basePath: string): string {
  const base = normalizePath(basePath).replace(/\/+$/, "");
  const absolute = normalizePath(entryPath);
  const relative = base && absolute.startsWith(`${base}/`)
    ? absolute.slice(base.length + 1)
    : base && absolute === base
      ? ""
      : absolute;
  return relative.replace(/^\/+/, "").replace(/\/+$/, "");
}

/** 把接口返回的目录条目转换为 @pierre/trees 需要的路径列表。 */
export function buildFileTreeData(
  entries: Iterable<FileBrowserEntry>,
  basePath: string,
  loadingDirs: ReadonlySet<string> = new Set(),
): FileTreeData {
  const pathSet = new Set<string>();
  const entriesByPath = new Map<string, FileBrowserEntry>();
  const normalizedLoading = new Set<string>();

  for (const dir of loadingDirs) {
    const rel = toRelativeTreePath(dir, basePath);
    if (rel) normalizedLoading.add(rel);
  }

  const walk = (items: Iterable<FileBrowserEntry>) => {
    for (const entry of items) {
      const clean = toRelativeTreePath(entry.path, basePath);
      if (!clean) continue;

      const treePath = entry.type === "dir" ? `${clean}/` : clean;
      pathSet.add(treePath);
      entriesByPath.set(treePath, entry);
      entriesByPath.set(clean, entry);
      if (entry.children?.length) walk(entry.children);
    }
  };

  walk(entries);
  return {
    paths: Array.from(pathSet).sort(),
    entries: entriesByPath,
    loadingDirs: normalizedLoading,
  };
}

export interface FileTreeViewProps {
  data: FileTreeData;
  onSelectDir?: (entry: FileBrowserEntry) => void;
  onOpenFile?: (entry: FileBrowserEntry) => void;
}

/** @pierre/trees 的文件/目录树适配器。 */
export function FileTreeView(props: FileTreeViewProps) {
  const {resolvedTheme} = useGlobalContext();
  const [host, setHost] = createSignal<HTMLDivElement | undefined>(undefined);
  let tree: FileTree | undefined;

  const themeClass = () => resolvedTheme() === "dark"
    ? "[color-scheme:dark] [--trees-bg-override:#0f172a] [--trees-fg-override:#cbd5e1] [--trees-fg-muted-override:#94a3b8] [--trees-bg-muted-override:#1e293b] [--trees-selected-bg-override:#312e81] [--trees-selected-fg-override:#e2e8f0] [--trees-border-color-override:#334155] [--trees-input-bg-override:#0f172a] [--trees-scrollbar-thumb-override:#475569]"
    : "[color-scheme:light] [--trees-bg-override:#f8fafc] [--trees-fg-override:#475569] [--trees-fg-muted-override:#94a3b8] [--trees-bg-muted-override:#f1f5f9] [--trees-selected-bg-override:#e0e7ff] [--trees-selected-fg-override:#3730a3] [--trees-border-color-override:#e2e8f0] [--trees-input-bg-override:#ffffff] [--trees-scrollbar-thumb-override:#cbd5e1]";

  const select = (selected: readonly string[]) => {
    if (!props.onSelectDir && !props.onOpenFile) return;
    const selectedPath = selected[0];
    if (!selectedPath) return;

    const normalized = normalizePath(selectedPath);
    const entry = props.data.entries.get(normalized)
      ?? props.data.entries.get(normalized.replace(/\/+$/, ""));
    if (!entry) return;

    if (entry.type === "dir" || entry.type === "symlink") {
      props.onSelectDir?.(entry);
    } else if (entry.type === "file") {
      props.onOpenFile?.(entry);
    }
  };

  createEffect(
    () => [host(), props.data.paths] as const,
    ([container, paths]) => {
      if (!container) return;
      if (!tree) {
        tree = new FileTree({
          paths,
          initialExpansion: "open",
          search: false,
          onSelectionChange: select,
        });
        tree.render({containerWrapper: container});
      } else {
        tree.resetPaths(paths);
      }
    },
  );

  onCleanup(() => {
    tree?.cleanUp();
    tree = undefined;
  });

  return (
    <div
      ref={setHost}
      class={`min-h-[240px] h-full w-full text-[12px] ${themeClass()}`}
      aria-label="文件目录树"
    />
  );
}
