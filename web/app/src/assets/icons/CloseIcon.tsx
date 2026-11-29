import {Icon} from "./Icon";
import svg from "./close.svg?raw";

export interface IconProps {
  class?: string;
}

/** 关闭图标。 */
export function CloseIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
