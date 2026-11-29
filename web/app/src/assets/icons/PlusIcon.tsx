import {Icon} from "./Icon";
import svg from "./plus.svg?raw";

export interface IconProps {
  class?: string;
}

/** 添加图标。 */
export function PlusIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
