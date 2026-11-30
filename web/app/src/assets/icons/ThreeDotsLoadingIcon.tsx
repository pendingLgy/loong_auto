import {Icon} from "./Icon";
import svg from "./three-dots-loading.svg?raw";

export interface IconProps {
  class?: string;
}

/** 三点加载图标。 */
export function ThreeDotsLoadingIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
