import {Icon} from "./Icon";
import svg from "./logout.svg?raw";

export interface IconProps {
  class?: string;
}

/** 退出 / 断开图标。 */
export function LogoutIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
