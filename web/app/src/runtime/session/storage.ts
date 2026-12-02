import type {LocalChatMessage, PendingChatMessage} from "./types";

const QUEUE_KEY = "loong.web.chat-queue";
const MESSAGES_PREFIX = "loong.web.chat-messages:";

function readJson<T>(storage: Storage, key: string, fallback: T): T {
  try {
    const raw = storage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function writeJson(storage: Storage, key: string, value: unknown): void {
  try {
    storage.setItem(key, JSON.stringify(value));
  } catch {
    // 存储不可用时仅保留内存状态。
  }
}

/** 队列与本地消息存储。 */
export interface ChatStorage {
  loadQueue: () => PendingChatMessage[];
  saveQueue: (items: PendingChatMessage[]) => void;
  loadMessages: (sessionId: string) => LocalChatMessage[];
  saveMessages: (sessionId: string, messages: LocalChatMessage[]) => void;
  removeSession: (sessionId: string) => void;
}

/** 创建基于 Web Storage 的聊天存储。 */
export function createChatStorage(storage: Storage): ChatStorage {
  return {
    loadQueue: () => {
      const value = readJson<unknown>(storage, QUEUE_KEY, []);
      return Array.isArray(value) ? value as PendingChatMessage[] : [];
    },
    saveQueue: (items) => {
      if (items.length === 0) {
        try {
          storage.removeItem(QUEUE_KEY);
        } catch {
          // 忽略存储异常。
        }
        return;
      }
      writeJson(storage, QUEUE_KEY, items);
    },
    loadMessages: (sessionId) => {
      const value = readJson<unknown>(storage, `${MESSAGES_PREFIX}${sessionId}`, []);
      return Array.isArray(value) ? value as LocalChatMessage[] : [];
    },
    saveMessages: (sessionId, messages) => {
      writeJson(storage, `${MESSAGES_PREFIX}${sessionId}`, messages);
    },
    removeSession: (sessionId) => {
      const session_key = `${MESSAGES_PREFIX}${sessionId}`
      storage.removeItem(session_key);
    }
  };
}



/** 清除所有本地聊天消息与待发送队列。 */
export function clearChatStorage(storage: Storage): void {
  try {
    storage.removeItem(QUEUE_KEY);
    const keys: string[] = [];
    for (let index = 0; index < storage.length; index += 1) {
      const key = storage.key(index);
      if (key?.startsWith(MESSAGES_PREFIX)) keys.push(key);
    }
    for (const key of keys) storage.removeItem(key);
  } catch {
    // 存储不可用时忽略。
  }
}
