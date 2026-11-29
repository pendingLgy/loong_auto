import {Icon} from "./Icon";
import svg from "./popular.svg?raw";

export interface IconProps {
  class?: string;
}

/** 热门供应商图标。 */
export function PopularIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
