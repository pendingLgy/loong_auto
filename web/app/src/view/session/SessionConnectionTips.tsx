import {Show} from "solid-js";
import {MessageTips} from "@loong/ui";

import {useSessionContext} from "../../context/SessionContext";

export function SessionConnectionTips() {
  const {connectionError, clearConnectionError} = useSessionContext();
  return (
    <Show when={connectionError()}>
      {(message) => (
        <MessageTips
          type="error"
          message={message()}
          duration={5000}
          onClose={clearConnectionError}
        />
      )}
    </Show>
  );
}
