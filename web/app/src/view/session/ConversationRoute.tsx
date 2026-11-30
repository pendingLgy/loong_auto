import {useParams} from "@solidjs/router";

import {ChatPanel} from "./ChatPanel";
import {Show} from "solid-js";

/** 动态对话路由组件。 */
export function ConversationRoute() {
  const params = useParams<{conversationId: string}>();
  return (
    <Show when={params.conversationId} keyed>
      {(conversationId) => (
        <ChatPanel conversationId={conversationId}/>
      )}
    </Show>
  );

}
