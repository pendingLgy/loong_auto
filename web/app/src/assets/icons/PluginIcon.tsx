import {Icon} from "./Icon";
import svg from "./plugin.svg?raw";

export interface IconProps {
  class?: string;
}

/** 插件图标。 */
export function PluginIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
