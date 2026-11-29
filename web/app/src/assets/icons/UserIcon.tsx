import {Icon} from "./Icon";
import svg from "./user.svg?raw";

export interface IconProps {
  class?: string;
}

/** 用户图标。 */
export function UserIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
