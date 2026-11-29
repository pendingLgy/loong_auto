import {Icon} from "./Icon";
import svg from "./settings.svg?raw";

export interface IconProps {
  class?: string;
}

/** 设置图标。 */
export function SettingsIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
