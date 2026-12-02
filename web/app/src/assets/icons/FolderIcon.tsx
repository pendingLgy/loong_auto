import {Icon} from "./Icon";
import svg from "./folder.svg?raw";

export interface IconProps {
  class?: string;
}

/** 工作区文件夹图标。 */
export function FolderIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
