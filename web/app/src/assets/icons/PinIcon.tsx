import {Icon} from "./Icon";
import svg from "./pin.svg?raw";

export interface IconProps {
  class?: string;
}

/** 固定图标。 */
export function PinIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
