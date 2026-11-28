import {createRouter} from "@solidjs/router";

import {MainLayout} from "../layout/MainLayout";
import {ChatPanel} from "./ChatPanel";
import {ConversationRoute} from "./ConversationRoute";

export const Router = createRouter({
  routes: [
    {
      path: "/",
      component: MainLayout,
      children: [
        {path: "/", component: ChatPanel},
        {path: "/chat/:conversationId", component: ConversationRoute},
      ],
    },
  ],
});
