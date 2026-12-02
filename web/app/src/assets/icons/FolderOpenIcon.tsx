import {Icon} from "./Icon";
import svg from "./folder-open.svg?raw";

export interface IconProps {
  class?: string;
}

/** 已展开工作区文件夹图标。 */
export function FolderOpenIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
