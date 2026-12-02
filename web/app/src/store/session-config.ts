import type {ChatPermission} from "@loong/ui";

export interface SessionUserConfig {
  workspace_id: string;
  permission: ChatPermission;
  provider: string;
  model: string;
  thinking_level: string;
}

const STORAGE_KEY = "loong.web.session.config";

type SessionConfigMap = Record<string, SessionUserConfig>;

function readMap(): SessionConfigMap {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    return parsed && typeof parsed === "object" ? parsed as SessionConfigMap : {};
  } catch {
    return {};
  }
}

/** 读取指定会话的用户选择配置。 */
export function readSessionConfig(sessionId: string): SessionUserConfig | null {
  if (!sessionId) return null;
  const value = readMap()[sessionId];
  if (!value || typeof value !== "object") return null;
  return {
    workspace_id: typeof value.workspace_id === "string" ? value.workspace_id : "",
    permission: value.permission === "edit" || value.permission === "full"
      ? value.permission
      : "read",
    provider: typeof value.provider === "string" ? value.provider : "",
    model: typeof value.model === "string" ? value.model : "",
    thinking_level: typeof value.thinking_level === "string" ? value.thinking_level : "",
  };
}

/** 保存指定会话的用户选择配置。 */
export function saveSessionConfig(sessionId: string, config: SessionUserConfig): void {
  if (!sessionId) return;
  try {
    const map = readMap();
    map[sessionId] = config;
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(map));
  } catch {
    // 存储不可用时仅保留内存状态。
  }
}


/** 清除全部会话用户选择配置。 */
export function clearSessionConfig(): void {
  try {
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // 存储不可用时忽略。
  }
}
