import {Icon} from "./Icon";
import dark from "./theme-dark.svg?raw";
import light from "./theme-light.svg?raw";

export interface ThemeIconProps {
  dark?: boolean;
  class?: string;
}

/** 浅色 / 深色主题切换图标。 */
export function ThemeIcon(props: ThemeIconProps) {
  return <Icon svg={props.dark ? dark : light} class={props.class} />;
}
