import {Icon} from "./Icon";
import svg from "./trash.svg?raw";

export interface IconProps {
  class?: string;
}

/** 删除图标。 */
export function TrashIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
