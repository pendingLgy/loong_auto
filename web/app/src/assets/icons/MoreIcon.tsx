import {Icon} from "./Icon";
import svg from "./more.svg?raw";

export interface IconProps {
  class?: string;
}

/** 更多操作图标。 */
export function MoreIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
