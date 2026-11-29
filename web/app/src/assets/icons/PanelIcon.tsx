import {Icon} from "./Icon";
import collapsed from "./panel-collapsed.svg?raw";
import expanded from "./panel-expanded.svg?raw";

export interface PanelIconProps {
  expanded?: boolean;
  class?: string;
}

/** 侧栏折叠 / 展开图标。 */
export function PanelIcon(props: PanelIconProps) {
  return <Icon svg={props.expanded ? expanded : collapsed} class={props.class} />;
}
