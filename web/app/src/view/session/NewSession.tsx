import {Show} from "solid-js";
import {useLocation} from "@solidjs/router";

import {ComposePromptEdit} from "./ComposePromptEdit";
import {useSessionContext} from "../../context/SessionContext";

/** 新会话：提示词输入居中的空状态页面。 */
export function NewSession() {
  const location = useLocation();
  const {createChatSelectWorkspace} = useSessionContext();


  return (
    <div class="grid h-full min-h-0 place-items-center p-4">
      <div class="w-full max-w-3xl">
        <Show
          when={createChatSelectWorkspace()}
          keyed
          fallback={<ComposePromptEdit/>}
        >
          {(workspace) => (
            <ComposePromptEdit selectedWorkspace={workspace}/>
          )}
        </Show>
      </div>
    </div>
  );
}
