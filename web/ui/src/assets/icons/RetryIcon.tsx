import {Icon} from "./Icon";
import svg from "./retry.svg?raw";

export interface IconProps {
  class?: string;
}

/** 重试图标。 */
export function RetryIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
