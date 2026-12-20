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
  activePlugin: Accessor<string | null>;
  pluginWorkspace: Accessor<WorkspaceResponse | null>;
  openWebAutoPlugins: Accessor<WorkspaceResponse[]>;
  openFileFunc: (entry: FileBrowserEntry) => void;
  selectFileFunc: (path: string) => void;
  showPluginsFunc: () => void;
  openWorkspaceFunc: (workspace: WorkspaceResponse) => void;
  openPluginFunc: (key: string, workspace: WorkspaceResponse) => void;
  selectWebAutoFunc: (workspaceId: string) => void;
  closeWebAutoFunc: (workspaceId: string) => void;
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
    const [activePlugin, setActivePlugin] = createSignal<string | null>(
      restored?.active_plugin && restored?.active_plugin_workspace
        ? restored.active_plugin
        : null,
    );
    const [pluginWorkspace, setPluginWorkspace] = createSignal<WorkspaceResponse | null>(
      restored?.active_plugin_workspace ?? null,
    );
    const restoredWebAutoPlugins = [...(restored?.open_web_auto_plugins ?? [])];
    if (
      restored?.active_plugin === "web-auto"
      && restored.active_plugin_workspace
      && !restoredWebAutoPlugins.some((workspace) => workspace.id === restored.active_plugin_workspace?.id)
    ) {
      restoredWebAutoPlugins.push(restored.active_plugin_workspace);
    }
    const [openWebAutoPlugins, setOpenWebAutoPlugins] = createSignal<WorkspaceResponse[]>(
      restoredWebAutoPlugins,
    );

    const activeFile = createMemo(() => {
      const path = activePath();
      return path ? openFiles().find((file) => file.path === path) ?? null : null;
    });

    const openFileFunc = (entry: FileBrowserEntry) => {
      setPluginsOpen(false);
      setActivePlugin(null);
      setPluginWorkspace(null);
      setOpenFiles((current) => current.some((file) => file.path === entry.path)
        ? current
        : [...current, entry]);
      setActivePath(entry.path);
    };

    const selectFileFunc = (path: string) => {
      setPluginsOpen(false);
      setActivePlugin(null);
      setPluginWorkspace(null);
      setActivePath(path);
    };

    const showPluginsFunc = () => {
      setPluginsOpen(true);
      setActivePath(null);
      setActivePlugin(null);
      setPluginWorkspace(null);
    };

    const openWorkspaceFunc = (workspace: WorkspaceResponse) => {
      setPluginsOpen(false);
      setActivePlugin(null);
      setPluginWorkspace(null);
      setActivePath(null);
      setOpenWorkspaces((current) => current.some((item) => item.id === workspace.id)
        ? current
        : [...current, workspace]);
      setActiveWorkspaceId(workspace.id);
    };

    const selectWorkspaceFunc = (id: string) => {
      setPluginsOpen(false);
      setActivePlugin(null);
      setPluginWorkspace(null);
      setActivePath(null);
      setActiveWorkspaceId(id);
    };

    const openPluginFunc = (key: string, workspace: WorkspaceResponse) => {
      setPluginsOpen(false);
      setActivePath(null);
      setActiveWorkspaceId(null);
      setActivePlugin(key);
      setPluginWorkspace(workspace);
      if (key === "web-auto") {
        setOpenWebAutoPlugins((current) => current.some((item) => item.id === workspace.id)
          ? current
          : [...current, workspace]);
      }
    };

    const selectWebAutoFunc = (workspaceId: string) => {
      const workspace = openWebAutoPlugins().find((item) => item.id === workspaceId);
      if (!workspace) return;
      setPluginsOpen(false);
      setActivePath(null);
      setActiveWorkspaceId(null);
      setActivePlugin("web-auto");
      setPluginWorkspace(workspace);
    };

    const closeWebAutoFunc = (workspaceId: string) => {
      const current = openWebAutoPlugins();
      const index = current.findIndex((item) => item.id === workspaceId);
      const remaining = current.filter((item) => item.id !== workspaceId);
      setOpenWebAutoPlugins(remaining);
      if (activePlugin() !== "web-auto" || pluginWorkspace()?.id !== workspaceId) return;
      const next = remaining[Math.min(index, remaining.length - 1)] ?? null;
      if (next) {
        setActivePlugin("web-auto");
        setPluginWorkspace(next);
      } else {
        setActivePlugin(null);
        setPluginWorkspace(null);
      }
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
      setActivePlugin(null);
      setPluginWorkspace(null);
      setOpenWebAutoPlugins([]);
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
        active_plugin: activePlugin(),
        active_plugin_workspace: pluginWorkspace(),
        open_web_auto_plugins: openWebAutoPlugins(),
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
      activePlugin,
      pluginWorkspace,
      openWebAutoPlugins,
      openFileFunc,
      selectFileFunc,
      showPluginsFunc,
      openWorkspaceFunc,
      openPluginFunc,
      selectWebAutoFunc,
      closeWebAutoFunc,
      selectWorkspaceFunc,
      closeWorkspaceFunc,
      closeFileFunc,
      resetTabsFunc,
    };
  },
});

export const useRightPanelContext = rightPanelCtx.use;
export const RightPanelProvider = rightPanelCtx.provider;
