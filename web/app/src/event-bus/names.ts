/** 跨组件事件名统一维护。 */
export const EVENT_NAMES = {
  workspace: {
    refreshSessions: "workspace:refresh-sessions",
    createChat: "workspace:create-chat"
  },
  auth: {
    logout: "auth:logout",
    exitClient: "auth:exit-client",
  },
  plugins: {
    openDirectoryBrowser: "plugins:open-directory-browser",
    openFile: "plugins:open-file",
  },
} as const;
