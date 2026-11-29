import {For, Show, createSignal} from "solid-js";

import {MessageTips, type MessageTipsType} from "../../../src";

const types: MessageTipsType[] = [
  "default",
  "primary",
  "info",
  "success",
  "warning",
  "error",
];

/** MessageTips 基础预览与使用文档。 */
export function MessageTipsPreview() {
  const [showAuto, setShowAuto] = createSignal(true);
  const [closed, setClosed] = createSignal("");

  return (
    <section class="grid gap-5">
      <div class="grid gap-1">
        <h2 class="m-0 text-lg font-semibold text-slate-900 dark:text-slate-100">
          MessageTips
        </h2>
        <p class="m-0 text-[12px] text-slate-500 dark:text-slate-400">
          消息提示组件，支持 6 种状态、自动关闭与关闭事件。
        </p>
      </div>

      <div class="grid gap-2">
        <h3 class="m-0 text-[13px] font-medium text-slate-700 dark:text-slate-200">
          全部类型
        </h3>
        <div class="grid gap-2">
          <For each={types}>
            {(type) => (
              <MessageTips
                type={type}
                message={`这是一条 ${type} 消息提示。`}
                duration={0}
                placement="inline"
              />
            )}
          </For>
        </div>
      </div>

      <div class="grid gap-2">
        <h3 class="m-0 text-[13px] font-medium text-slate-700 dark:text-slate-200">
          自动关闭（3 秒）
        </h3>
        <Show
          when={showAuto()}
          fallback={(
            <button
              type="button"
              onClick={() => {
                setShowAuto(true);
                setClosed("");
              }}
              class="w-fit rounded-md border border-slate-300 px-3 py-1 text-[12px] text-slate-600 outline-none transition hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              重新显示
            </button>
          )}
        >
          <MessageTips
            type="success"
            message="消息已发送，3 秒后自动关闭。"
            onClose={() => {
              setShowAuto(false);
              setClosed("自动关闭事件已触发");
            }}
          />
        </Show>
        <Show when={closed()}>
          <p class="m-0 text-[12px] text-slate-500 dark:text-slate-400">
            {closed()}
          </p>
        </Show>
      </div>

      <div class="grid gap-2">
        <h3 class="m-0 text-[13px] font-medium text-slate-700 dark:text-slate-200">
          使用文档
        </h3>
        <pre class="m-0 overflow-auto rounded-lg bg-slate-950 p-3 text-[12px] leading-5 text-slate-200">
{`<MessageTips
  type="success"
  message="保存成功"
  duration={3000}
  onClose={() => console.log("closed")}
/>`}
        </pre>
        <div class="overflow-auto">
          <table class="w-full border-collapse text-left text-[12px]">
            <thead>
              <tr class="border-b border-slate-200 dark:border-slate-700">
                <th class="px-2 py-1.5 font-medium">参数</th>
                <th class="px-2 py-1.5 font-medium">类型</th>
                <th class="px-2 py-1.5 font-medium">默认值</th>
                <th class="px-2 py-1.5 font-medium">说明</th>
              </tr>
            </thead>
            <tbody>
              <tr class="border-b border-slate-100 dark:border-slate-800">
                <td class="px-2 py-1.5">type</td>
                <td class="px-2 py-1.5">MessageTipsType</td>
                <td class="px-2 py-1.5">default</td>
                <td class="px-2 py-1.5">消息类型</td>
              </tr>
              <tr class="border-b border-slate-100 dark:border-slate-800">
                <td class="px-2 py-1.5">message</td>
                <td class="px-2 py-1.5">string</td>
                <td class="px-2 py-1.5">必填</td>
                <td class="px-2 py-1.5">消息内容</td>
              </tr>
              <tr class="border-b border-slate-100 dark:border-slate-800">
                <td class="px-2 py-1.5">duration</td>
                <td class="px-2 py-1.5">number</td>
                <td class="px-2 py-1.5">3000</td>
                <td class="px-2 py-1.5">自动关闭毫秒数，≤0 不自动关闭</td>
              </tr>
              <tr class="border-b border-slate-100 dark:border-slate-800">
                <td class="px-2 py-1.5">placement</td>
                <td class="px-2 py-1.5">"popup" | "inline"</td>
                <td class="px-2 py-1.5">popup</td>
                <td class="px-2 py-1.5">弹出框或行内展示</td>
              </tr>
              <tr>
                <td class="px-2 py-1.5">onClose</td>
                <td class="px-2 py-1.5">() =&gt; void</td>
                <td class="px-2 py-1.5">-</td>
                <td class="px-2 py-1.5">自动关闭或点击关闭按钮时触发</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
