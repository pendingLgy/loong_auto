import {Icon} from "./Icon";
import svg from "./operation.svg?raw";

export interface IconProps {
  class?: string;
}

/** 操作图标。 */
export function OperationIcon(props: IconProps) {
  return <Icon svg={svg} class={props.class} />;
}
