import {createEffect, onCleanup, onSettled} from "solid-js";
import {FileTree} from "@pierre/trees";
import type {FileBrowserEntry} from "@loong/web-api";

import {useGlobalContext} from "../../../context/GlobalContext";

export interface FileTreeData {
  paths: string[];
  entries: Map<string, FileBrowserEntry>;
}

function normalizePath(path: string): string {
  return path.replace(/\\/g, "/");
}

/** 把接口返回的绝对目录树转换为 @pierre/trees 需要的路径列表。 */
export function buildFileTreeData(
  entries: FileBrowserEntry[],
  basePath: string,
): FileTreeData {
  const base = normalizePath(basePath).replace(/\/+$/, "");
  const paths: string[] = [];
  const entriesByPath = new Map<string, FileBrowserEntry>();

  const walk = (items: FileBrowserEntry[]) => {
    for (const entry of items) {
      const absolute = normalizePath(entry.path);
      const relative = base && absolute.startsWith(`${base}/`)
        ? absolute.slice(base.length + 1)
        : base && absolute === base
          ? ""
          : absolute;
      const clean = relative.replace(/^\/+/, "").replace(/\/+$/, "");
      if (!clean) continue;

      const treePath = entry.type === "dir" ? `${clean}/` : clean;
      paths.push(treePath);
      entriesByPath.set(treePath, entry);
      entriesByPath.set(clean, entry);
      if (entry.children) walk(entry.children);
    }
  };

  walk(entries);
  return {paths, entries: entriesByPath};
}

export interface FileTreeViewProps {
  data: FileTreeData;
  onSelect?: (path: string) => void;
  onOpenFile?: (entry: FileBrowserEntry) => void;
}

/** @pierre/trees 的文件/目录树适配器。 */
export function FileTreeView(props: FileTreeViewProps) {
  const {resolvedTheme} = useGlobalContext();
  let host: HTMLDivElement | undefined;
  let tree: FileTree | undefined;

  const themeClass = () => resolvedTheme() === "dark"
    ? "[color-scheme:dark] [--trees-bg-override:#0f172a] [--trees-fg-override:#cbd5e1] [--trees-fg-muted-override:#94a3b8] [--trees-bg-muted-override:#1e293b] [--trees-selected-bg-override:#312e81] [--trees-selected-fg-override:#e2e8f0] [--trees-border-color-override:#334155] [--trees-input-bg-override:#0f172a] [--trees-scrollbar-thumb-override:#475569]"
    : "[color-scheme:light] [--trees-bg-override:#f8fafc] [--trees-fg-override:#475569] [--trees-fg-muted-override:#94a3b8] [--trees-bg-muted-override:#f1f5f9] [--trees-selected-bg-override:#e0e7ff] [--trees-selected-fg-override:#3730a3] [--trees-border-color-override:#e2e8f0] [--trees-input-bg-override:#ffffff] [--trees-scrollbar-thumb-override:#cbd5e1]";

  const select = (selected: readonly string[]) => {
    if (!props.onSelect && !props.onOpenFile) return;
    const selectedPath = selected[0];
    if (!selectedPath) return;
    const normalized = normalizePath(selectedPath);
    const entry = props.data.entries.get(normalized)
      ?? props.data.entries.get(normalized.replace(/\/+$/, ""));
    if (!entry) return;
    if (entry.type === "dir" || entry.type === "symlink") {
      props.onSelect?.(entry.path);
    } else if (entry.type === "file") {
      props.onOpenFile?.(entry);
    }
  };

  onSettled(() => {
    if (!host) return;
    tree = new FileTree({
      paths: props.data.paths,
      initialExpansion: "open",
      search: false,
      onSelectionChange: select,
    });
    tree.render({containerWrapper: host});
  });

  createEffect(
    () => props.data.paths,
    (paths) => {
      tree?.resetPaths(paths);
    },
  );

  onCleanup(() => {
    tree?.cleanUp();
    tree = undefined;
  });

  return (
    <div
      ref={host}
      class={`min-h-[240px] h-full w-full text-[12px] ${themeClass()}`}
      aria-label="文件目录树"
    />
  );
}
