import {type Accessor, createEffect, createMemo, createSignal, onCleanup} from "solid-js";
import type {FileBrowserEntry, WorkspaceResponse} from "@loong/web-api";

import {EVENT_NAMES, appEvents} from "../event-bus";
import {createSimpleContext} from "./ContextHelper";
import {
  clearRightPanelState,
  readRightPanelState,
  saveRightPanelState,
} from "../store/right-panel";

export interface RightPanelContextValue {
  openFiles: Accessor<FileBrowserEntry[]>;
  activePath: Accessor<string | null>;
  activeFile: Accessor<FileBrowserEntry | null>;
  openWorkspacePlugins: Accessor<WorkspaceResponse[]>;
  activeWorkspaceId: Accessor<string | null>;
  pluginsOpen: Accessor<boolean>;
  openFileFunc: (entry: FileBrowserEntry) => void;
  selectFileFunc: (path: string) => void;
  showPluginsFunc: () => void;
  openWorkspaceFunc: (workspace: WorkspaceResponse) => void;
  selectWorkspaceFunc: (id: string) => void;
  closeWorkspaceFunc: (id: string) => void;
  closeFileFunc: (path: string) => void;
  resetTabsFunc: () => void;
}

const rightPanelCtx = createSimpleContext<RightPanelContextValue>({
  name: "RightPanelContext",
  gate: true,
  init: () => {
    const restored = readRightPanelState();
    const [openFiles, setOpenFiles] = createSignal<FileBrowserEntry[]>(
      restored?.tabs ?? [],
    );
    const [activePath, setActivePath] = createSignal<string | null>(
      restored?.active_path ?? null,
    );
    const [openWorkspacePlugins, setOpenWorkspaces] = createSignal<WorkspaceResponse[]>(
      restored?.workspaces ?? [],
    );
    const [activeWorkspaceId, setActiveWorkspaceId] = createSignal<string | null>(
      restored?.active_workspace_id ?? null,
    );
    const [pluginsOpen, setPluginsOpen] = createSignal(
      restored?.plugins_open ?? false,
    );

    const activeFile = createMemo(() => {
      const path = activePath();
      return path ? openFiles().find((file) => file.path === path) ?? null : null;
    });

    const openFileFunc = (entry: FileBrowserEntry) => {
      setPluginsOpen(false);
      setOpenFiles((current) => current.some((file) => file.path === entry.path)
        ? current
        : [...current, entry]);
      setActivePath(entry.path);
    };

    const selectFileFunc = (path: string) => {
      setPluginsOpen(false);
      setActivePath(path);
    };

    const showPluginsFunc = () => {
      setPluginsOpen(true);
      setActivePath(null);
    };

    const openWorkspaceFunc = (workspace: WorkspaceResponse) => {
      setPluginsOpen(false);
      setActivePath(null);
      setOpenWorkspaces((current) => current.some((item) => item.id === workspace.id)
        ? current
        : [...current, workspace]);
      setActiveWorkspaceId(workspace.id);
    };

    const selectWorkspaceFunc = (id: string) => {
      setPluginsOpen(false);
      setActivePath(null);
      setActiveWorkspaceId(id);
    };

    const closeWorkspaceFunc = (id: string) => {
      const current = openWorkspacePlugins();
      const index = current.findIndex((workspace) => workspace.id === id);
      const remaining = current.filter((workspace) => workspace.id !== id);
      setOpenWorkspaces(remaining);
      if (activeWorkspaceId() !== id) return;
      setActiveWorkspaceId(remaining[Math.min(index, remaining.length - 1)]?.id ?? null);
    };

    const offOpenDirectory = appEvents.on(
      EVENT_NAMES.plugins.openDirectoryBrowser,
      ({workspace}) => openWorkspaceFunc(workspace),
    );
    onCleanup(offOpenDirectory);

    const offOpenFile = appEvents.on(
      EVENT_NAMES.plugins.openFile,
      ({file}) => openFileFunc(file),
    );
    onCleanup(offOpenFile);

    const closeFileFunc = (path: string) => {
      const current = openFiles();
      const index = current.findIndex((file) => file.path === path);
      const remaining = current.filter((file) => file.path !== path);
      setOpenFiles(remaining);
      if (activePath() !== path) return;
      const next = remaining[Math.min(index, remaining.length - 1)] ?? null;
      setActivePath(next?.path ?? null);
    };

    const resetTabsFunc = () => {
      setOpenFiles([]);
      setActivePath(null);
    };

    const clearAll = () => {
      setOpenFiles([]);
      setActivePath(null);
      setOpenWorkspaces([]);
      setActiveWorkspaceId(null);
      setActiveWorkspaceId(null);
      clearRightPanelState();
    };

    const offLogout = appEvents.on(EVENT_NAMES.auth.logout, clearAll);
    onCleanup(offLogout);

    const offExitClient = appEvents.on(EVENT_NAMES.auth.exitClient, clearAll);
    onCleanup(offExitClient);

    createEffect(
      () => ({
        tabs: openFiles(),
        active_path: activePath(),
        workspaces: openWorkspacePlugins(),
        active_workspace_id: activeWorkspaceId(),
        plugins_open: pluginsOpen(),
      }),
      (state) => saveRightPanelState(state),
    );

    return {
      openFiles,
      activePath,
      activeFile,
      openWorkspacePlugins,
      activeWorkspaceId,
      pluginsOpen,
      openFileFunc,
      selectFileFunc,
      showPluginsFunc,
      openWorkspaceFunc,
      selectWorkspaceFunc,
      closeWorkspaceFunc,
      closeFileFunc,
      resetTabsFunc,
    };
  },
});

export const useRightPanelContext = rightPanelCtx.use;
export const RightPanelProvider = rightPanelCtx.provider;
