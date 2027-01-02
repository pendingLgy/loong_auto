import type {MessageKey} from "../../runtime/i18n/en-US";
import {FolderOpenIcon} from "../../assets/icons/FolderOpenIcon";

export interface PluginDefinition {
  key: string;
  titleKey: MessageKey;
  titleFallback: string;
  descriptionKey: MessageKey;
  descriptionFallback: string;
  icon: typeof FolderOpenIcon;
  action: "workspace-directory" | "web-auto";
}

/** 右侧栏插件注册表；新增插件在这里追加。 */
export const PLUGINS: PluginDefinition[] = [
  {
    key: "workspace-directory",
    titleKey: "files.plugin.directory",
    titleFallback: "工作区目录浏览",
    descriptionKey: "files.plugin.directoryDesc",
    descriptionFallback: "选择工作区并浏览目录与文件",
    icon: FolderOpenIcon,
    action: "workspace-directory",
  },
];
