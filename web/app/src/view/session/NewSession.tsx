import {createEffect, createSignal, Show} from "solid-js";
import {useLocation} from "@solidjs/router";
import type {WorkspaceResponse} from "@loong/web-api";

import {consumePendingNewChatWorkspace} from "../../store/new-chat";
import {ComposePromptEdit} from "./ComposePromptEdit";

/** 新会话：提示词输入居中的空状态页面。 */
export function NewSession() {
  const location = useLocation();
  const [selectedWorkspace, setSelectedWorkspace] =
    createSignal<WorkspaceResponse | null>(consumePendingNewChatWorkspace());

  createEffect(
    () => location.key,
    () => {
      const pending = consumePendingNewChatWorkspace();
      if (pending) setSelectedWorkspace(pending);
    },
  );

  return (
    <div class="grid h-full min-h-0 place-items-center p-4">
      <div class="w-full max-w-3xl">
        <Show
          when={selectedWorkspace()}
          keyed
          fallback={<ComposePromptEdit />}
        >
          {(workspace) => (
            <ComposePromptEdit selectedWorkspace={workspace} />
          )}
        </Show>
      </div>
    </div>
  );
}
