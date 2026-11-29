import {Icon} from "./Icon";
import svg from "./chevron-left.svg?raw";

export interface IconProps {
  class?: string;
}

/** 返回图标。 */
export function ChevronLeftIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
