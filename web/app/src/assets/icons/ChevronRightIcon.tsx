import {Icon} from "./Icon";
import svg from "./chevron-right.svg?raw";

export interface IconProps {
  class?: string;
}

/** 向右箭头图标。 */
export function ChevronRightIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
