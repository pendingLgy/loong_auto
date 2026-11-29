import {Icon} from "./Icon";
import svg from "./server.svg?raw";

export interface IconProps {
  class?: string;
}

/** 服务器图标。 */
export function ServerIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
