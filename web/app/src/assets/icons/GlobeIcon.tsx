import {Icon} from "./Icon";
import svg from "./globe.svg?raw";

export interface IconProps {
  class?: string;
}

/** 国际化图标。 */
export function GlobeIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
