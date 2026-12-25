import {Show} from "solid-js";
import {MessageTips} from "@loong/ui";

import {useChatContext} from "../../context/ChatContext";

export function SessionConnectionTips() {
  const {connectionError, clearConnectionError} = useChatContext();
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
