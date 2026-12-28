import {For, Show, createMemo, createSignal} from "solid-js";

import {useUiI18n} from "../i18n";
import type {ChatTool} from "./ChatToolList";

export interface ChatToolApprovalProps {
  tools?: ChatTool[];
  onApprove?: (tool: ChatTool) => void | Promise<void>;
  onReject?: (tool: ChatTool) => void | Promise<void>;
}

function ApprovalItem(props: {
  tool: ChatTool;
  onApprove?: (tool: ChatTool) => void | Promise<void>;
  onReject?: (tool: ChatTool) => void | Promise<void>;
  onHandled: (id: string) => void;
}) {
  const { t } = useUiI18n();
  const [acting, setActing] = createSignal(false);
  const [error, setError] = createSignal("");
  const [expanded, setExpanded] = createSignal(false);

  const act = async (approved: boolean) => {
    if (acting()) return;
    const handler = approved ? props.onApprove : props.onReject;
    if (!handler) return;
    setActing(true);
    setError("");
    try {
      await handler(props.tool);
      props.onHandled(props.tool.id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setActing(false);
    }
  };

  return (
    <div class="rounded-lg border border-amber-200 bg-amber-50/60 p-2 dark:border-amber-500/30 dark:bg-amber-500/10">
      <div class="flex items-center justify-between gap-2">
        <div class="flex min-w-0 flex-1 items-center">
          <button
            type="button"
            aria-label={t("chat.showDetails", "查看详情")}
            aria-expanded={expanded() ? "true" : "false"}
            onClick={() => setExpanded((prev) => !prev)}
            class="inline-flex min-w-0 items-center gap-1 rounded px-1 py-0.5 text-amber-800/80 outline-none transition hover:bg-amber-200/50 hover:text-amber-950 focus-visible:ring-2 focus-visible:ring-amber-500/40 dark:text-amber-300/80 dark:hover:bg-amber-500/20 dark:hover:text-amber-200"
          >
            <span class="shrink-0 font-mono text-[10px] leading-none">
              {expanded() ? "▾" : "▸"}
            </span>
            <span class="truncate text-[12px] font-medium leading-none text-slate-700 dark:text-slate-200">
              {props.tool.description || props.tool.name}
            </span>
          </button>
        </div>
        <div class="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            disabled={acting()}
            onClick={() => void act(false)}
            class="inline-flex h-7 items-center rounded-md border border-red-300 px-2 text-[11px] leading-none text-red-600 outline-none transition hover:border-red-400 hover:text-red-700 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-red-500/40 dark:border-red-700/70 dark:text-red-400"
          >
            {t("chat.reject", "拒绝")}
          </button>
          <button
            type="button"
            disabled={acting()}
            onClick={() => void act(true)}
            class="inline-flex h-7 items-center rounded-md border border-emerald-300 px-2 text-[11px] font-medium leading-none text-emerald-600 outline-none transition hover:border-emerald-400 hover:text-emerald-700 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-emerald-500/40 dark:border-emerald-700/70 dark:text-emerald-400"
          >
            {t("chat.approve", "同意")}
          </button>
        </div>
      </div>

      <Show when={props.tool.content}>
        <Show when={expanded()}>
          <pre class="mt-1.5 mb-0 max-h-32 overflow-auto whitespace-pre-wrap break-words rounded bg-white/70 p-2 font-mono text-[11px] leading-5 text-slate-600 dark:bg-slate-900/50 dark:text-slate-300">
            {props.tool.content}
          </pre>
        </Show>
      </Show>

      <Show when={error()}>
        <p role="alert" class="m-0 mt-2 text-[11px] text-red-600 dark:text-red-400">
          {error()}
        </p>
      </Show>
    </div>
  );
}

/** 待审核工具列表；仅在有 pending 工具时显示。 */
export function ChatToolApproval(props: ChatToolApprovalProps) {
  const {t} = useUiI18n();
  const [handled, setHandled] = createSignal<Set<string>>(new Set());

  const pending = createMemo(() =>
    (props.tools ?? []).filter((tool) =>
      tool.status === "pending"
      && (tool.toolCallStatus ?? "pending") === "pending"
      && !handled().has(tool.id)
      && Boolean(props.onApprove || props.onReject)));

  const markHandled = (id: string) => {
    setHandled((current) => {
      const next = new Set(current);
      next.add(id);
      return next;
    });
  };

  return (
    <Show when={pending().length > 0}>
      <section class="w-full rounded-lg mt-1">
        <header class="mb-2 flex items-center gap-1.5 px-1">
          <span class="h-1.5 w-1.5 rounded-full bg-amber-500" aria-hidden="true" />
          <span class="text-[12px] font-medium text-amber-700 dark:text-amber-300">
            {t("chat.pendingApproval", "等待审核")}
          </span>
          <span class="text-[11px] text-amber-600/70 dark:text-amber-400/70">
            {pending().length}
          </span>
        </header>
        <div class="grid max-h-72 gap-2 overflow-y-auto overscroll-contain pr-1">
          <For each={pending()}>
            {(tool) => (
              <ApprovalItem
                tool={tool}
                onApprove={props.onApprove}
                onReject={props.onReject}
                onHandled={markHandled}
              />
            )}
          </For>
        </div>
      </section>
    </Show>
  );
}
