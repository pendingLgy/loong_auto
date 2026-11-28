import {createRouter} from "@solidjs/router";

import {MainLayout} from "../layout/MainLayout";
import {NewSession} from "./NewSession";
import {ConversationRoute} from "./ConversationRoute";

export const Router = createRouter({
  routes: [
    {
      path: "/",
      component: MainLayout,
      children: [
        {path: "/", component: NewSession},
        {path: "/chat/:conversationId", component: ConversationRoute},
      ],
    },
  ],
});
