import {Icon} from "./Icon";
import svg from "./key.svg?raw";

export interface IconProps {
  class?: string;
}

/** 密码 / 钥匙图标。 */
export function KeyIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
