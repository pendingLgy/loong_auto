import {ComposePromptEdit} from "./ComposePromptEdit";

/** 新会话：提示词输入居中的空状态页面。 */
export function NewSession() {
  return (
    <div class="grid h-full min-h-0 place-items-center p-4">
      <div class="w-full max-w-3xl">
        <ComposePromptEdit />
      </div>
    </div>
  );
}
