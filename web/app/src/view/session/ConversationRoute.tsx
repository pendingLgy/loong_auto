import {useParams} from "@solidjs/router";

import {ChatPanel} from "./ChatPanel";

/** 动态对话路由组件。 */
export function ConversationRoute() {
  const params = useParams<{conversationId: string}>();
  return <ChatPanel conversationId={params.conversationId} />;
}
