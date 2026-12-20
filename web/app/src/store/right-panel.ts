import type {FileBrowserEntry, WorkspaceResponse} from "@loong/web-api";

export interface RightPanelState {
  tabs: FileBrowserEntry[];
  active_path: string | null;
  workspaces: WorkspaceResponse[];
  active_workspace_id: string | null;
  plugins_open: boolean;
  active_plugin: string | null;
  active_plugin_workspace: WorkspaceResponse | null;
  open_web_auto_plugins: WorkspaceResponse[];
}

const STORAGE_KEY = "loong.web.right-panel";

function isWorkspace(value: unknown): value is WorkspaceResponse {
  if (!value || typeof value !== "object") return false;
  const workspace = value as Partial<WorkspaceResponse>;
  return typeof workspace.id === "string"
    && (workspace.name === null || typeof workspace.name === "string")
    && Array.isArray(workspace.path);
}

function isEntry(value: unknown): value is FileBrowserEntry {
  if (!value || typeof value !== "object") return false;
  const entry = value as Partial<FileBrowserEntry>;
  return typeof entry.name === "string"
    && typeof entry.path === "string"
    && typeof entry.type === "string";
}

/** 读取右侧栏打开的文件标签与工作区标签。 */
export function readRightPanelState(): RightPanelState | null {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<RightPanelState> & {
      directory_workspace?: unknown;
      active_workspace_id?: unknown;
    } | null;
    const tabs = Array.isArray(parsed?.tabs)
      ? parsed.tabs.filter(isEntry)
      : [];
    const activePath = typeof parsed?.active_path === "string"
      && tabs.some((tab) => tab.path === parsed.active_path)
      ? parsed.active_path
      : null;
    const workspaces = Array.isArray(parsed?.workspaces)
      ? parsed.workspaces.filter(isWorkspace)
      : [];
    // 兼容旧版本的单工作区字段。
    if (workspaces.length === 0 && isWorkspace(parsed?.directory_workspace)) {
      workspaces.push(parsed.directory_workspace);
    }
    const activeWorkspaceId = typeof parsed?.active_workspace_id === "string"
      && workspaces.some((workspace) => workspace.id === parsed.active_workspace_id)
      ? parsed.active_workspace_id
      : workspaces[0]?.id ?? null;
    return {
      tabs,
      active_path: activePath,
      workspaces,
      active_workspace_id: activeWorkspaceId,
      plugins_open: parsed?.plugins_open === true,
      active_plugin: typeof parsed?.active_plugin === "string" ? parsed.active_plugin : null,
      active_plugin_workspace: isWorkspace(parsed?.active_plugin_workspace)
        ? parsed.active_plugin_workspace
        : null,
      open_web_auto_plugins: Array.isArray(parsed?.open_web_auto_plugins)
        ? parsed.open_web_auto_plugins.filter(isWorkspace)
        : [],
    };
  } catch {
    return null;
  }
}

/** 保存右侧栏打开的文件标签与工作区标签。 */
export function saveRightPanelState(state: RightPanelState): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // 存储不可用时由 Context 保留内存状态。
  }
}



/** 清除右侧栏标签并通知已挂载的 Context。 */
export function clearRightPanelState(): void {
  try {
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // 存储不可用时仍通知内存状态清理。
  }
}
