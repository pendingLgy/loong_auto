import {Icon} from "./Icon";
import svg from "./pin-off.svg?raw";

export interface IconProps {
  class?: string;
}

/** 取消固定图标。 */
export function PinOffIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
