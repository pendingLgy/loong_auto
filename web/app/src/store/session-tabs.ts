import type {SessionResponse} from "@loong/web-api";

export interface SessionTabsStorage {
  tabs: SessionResponse[];
  pinned_ids: string[];
}

const STORAGE_KEY = "loong.web.session-tabs";

/** 读取本地已打开会话标签。 */
export function readSessionTabs(): SessionTabsStorage | null {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SessionTabsStorage> | null;
    if (!parsed || !Array.isArray(parsed.tabs)) return null;
    return {
      tabs: parsed.tabs as SessionResponse[],
      pinned_ids: Array.isArray(parsed.pinned_ids)
        ? parsed.pinned_ids.filter((id): id is string => typeof id === "string")
        : [],
    };
  } catch {
    return null;
  }
}

/** 保存已打开会话标签。 */
export function saveSessionTabs(
  tabs: SessionResponse[],
  pinnedIds: Iterable<string>,
): void {
  try {
    const ids = [...pinnedIds];
    if (tabs.length === 0 && ids.length === 0) {
      window.localStorage.removeItem(STORAGE_KEY);
      return;
    }

    const state: SessionTabsStorage = {
      tabs,
      pinned_ids: ids,
    };
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // 存储不可用时仅保留内存状态。
  }
}


/** 清除本地已打开会话标签。 */
export function clearSessionTabs(): void {
  try {
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // 存储不可用时忽略。
  }
}
