import close from "./close.svg?raw";

import {Icon} from "./Icon";

export function CloseIcon(props: {class?: string}) {
  return <Icon svg={close} class={props.class} />;
}
