import {
  For,
  Show,
  createMemo,
  createSignal,
  onCleanup,
} from "solid-js";

import {CheckIcon, ChevronRightIcon, CopyIcon} from "../assets/icons";
import {useUiI18n} from "../i18n";
import {copyText} from "./copy";

export type ChatToolStatus = "pending" | "approved" | "rejected";
export type ChatToolCallStatus = "pending" | "running" | "success" | "failed";

export interface ChatTool {
  id: string;
  name: string;
  description?: string;
  content: string;
  result?: string;
  dangerous?: boolean;
  status?: ChatToolStatus;
  toolCallStatus?: ChatToolCallStatus;
  created?: number | string | null;
}

export interface ChatThinkingMessage {
  id: string;
  content: string;
  created?: number | string | null;
}

export interface ChatToolListProps {
  scopeKey?: string;
  currentTool?: string;
  tools?: ChatTool[];
  thinkingMessages?: ChatThinkingMessage[];
  toolContentMaxHeightClass?: string;
  toolResultMaxHeightClass?: string;
  defaultBlockOpen?: boolean;
  onLayoutChange?: () => void;
}

// 按 scopeKey（如 conversationId / messageKey）分桶持久化展开状态，避免虚拟列表重算或复用丢失
const expandedToolBuckets = new Map<string, Set<string>>();
const expandedThinkingBuckets = new Map<string, Set<string>>();
const blockOpenBuckets = new Map<string, boolean>();

const DEFAULT_SCOPE = "__default__";

function getBucket(map: Map<string, Set<string>>, scope: string): Set<string> {
  let bucket = map.get(scope);
  if (!bucket) {
    bucket = new Set<string>();
    map.set(scope, bucket);
  }
  return bucket;
}

function SummaryArrow(props: {class: string}) {
  return (
    <ChevronRightIcon
      class={`shrink-0 opacity-60 transition-transform ${props.class}`}
    />
  );
}

function syncDetailsOpen(el: HTMLDetailsElement | undefined, desired: boolean) {
  if (!el) return;
  if (el.open !== desired) {
    el.open = desired;
  }
}

function ToolItem(props: {
  tool: ChatTool;
  maxHeightClass: string;
  resultMaxHeightClass: string;
  open: boolean;
  onToggle: (open: boolean) => void;
}) {
  const {t} = useUiI18n();
  const [copied, setCopied] = createSignal(false);
  let timer: ReturnType<typeof setTimeout> | undefined;

  onCleanup(() => {
    if (timer) clearTimeout(timer);
  });

  const copy = async () => {
    if (!await copyText(props.tool.content)) return;
    setCopied(true);
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => setCopied(false), 1500);
  };

  const callStatus = () => props.tool.toolCallStatus ?? "pending";
  const isWaitingApproval = () =>
    props.tool.status === "pending" && callStatus() === "pending";
  const statusDotClass = () => isWaitingApproval()
    ? "bg-amber-500"
    : ({
      pending: "bg-slate-400",
      running: "bg-indigo-500 animate-pulse",
      success: "bg-emerald-500",
      failed: "bg-red-500",
    }[callStatus()]);
  const statusLabel = () => isWaitingApproval()
    ? t("chat.pendingApproval", "等待审核")
    : ({
      pending: t("chat.toolPending", "未执行"),
      running: t("chat.running", "运行中"),
      success: t("chat.toolSuccess", "已完成"),
      failed: t("chat.toolFailed", "执行失败"),
    }[callStatus()]);
  const statusTextClass = () => isWaitingApproval()
    ? "text-amber-600 dark:text-amber-400"
    : ({
      pending: "text-slate-400 dark:text-slate-500",
      running: "text-indigo-600 dark:text-indigo-300",
      success: "text-emerald-600 dark:text-emerald-400",
      failed: "text-red-600 dark:text-red-400",
    }[callStatus()]);

  return (
    <details
      ref={(el) => syncDetailsOpen(el, props.open)}
      class="group/tool-item"
      prop:open={props.open}
      onToggle={(e) => {
        const nextOpen = (e.currentTarget as HTMLDetailsElement).open;
        if (nextOpen !== props.open) {
          props.onToggle(nextOpen);
        }
      }}
    >
      <summary class="flex cursor-pointer list-none select-none items-center gap-2 px-2 py-1.5 text-[12px] text-slate-600 outline-none transition focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-300 [&::-webkit-details-marker]:hidden">
        <span class={`h-1.5 w-1.5 shrink-0 rounded-full ${statusDotClass()}`} aria-hidden="true" />
        <span class="min-w-0 truncate">{props.tool.description || props.tool.name}</span>
        <SummaryArrow class="h-4 w-4 group-open/tool-item:rotate-90" />
        <span class={`shrink-0 flex-1 text-end text-[10px] ${statusTextClass()}`}>{statusLabel()}</span>
      </summary>
      <div class="relative">
        <button
          type="button"
          onClick={copy}
          aria-label={copied() ? t("chat.copied", "已复制") : t("chat.copyToolContent", "复制工具内容")}
          title={copied() ? t("chat.copied", "已复制") : t("chat.copyToolContent", "复制工具内容")}
          class="absolute right-2 top-2 z-10 grid h-6 w-6 place-items-center rounded bg-white/90 text-slate-400 outline-none transition hover:text-slate-600 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:bg-slate-900/90 dark:text-slate-500 dark:hover:text-slate-300"
        >
          {copied()
            ? <CheckIcon class="h-3.5 w-3.5 text-emerald-500" />
            : <CopyIcon class="h-3.5 w-3.5" />}
        </button>
        <div class={`mt-1 overflow-auto rounded-md bg-slate-100 p-2 pr-9 text-[11px] leading-5 text-slate-700 dark:bg-slate-800 dark:text-slate-200 ${props.maxHeightClass}`}>
          <pre class="m-0 whitespace-pre-wrap break-words font-mono">{props.tool.content}</pre>
        </div>
      </div>

      <Show when={props.tool.result !== undefined}>
        <div class="pb-2">
          <div class="mb-1 px-2 mt-2 text-[11px] font-medium text-slate-500 dark:text-slate-400">
            {t("chat.toolResult", "执行结果")}
          </div>
          <div class={`overflow-auto rounded-md bg-emerald-50/70 p-2 text-[11px] leading-5 text-slate-700 dark:bg-emerald-500/10 dark:text-slate-200 ${props.resultMaxHeightClass}`}>
            <pre class="m-0 whitespace-pre-wrap break-words font-mono">{props.tool.result}</pre>
          </div>
        </div>
      </Show>
    </details>
  );
}

function createdTime(value: number | string | null | undefined): number {
  if (value === null || value === undefined || value === "") return 0;
  const numeric = Number(value);
  if (!Number.isNaN(numeric)) {
    return numeric < 1_000_000_000_000 ? numeric * 1000 : numeric;
  }
  const parsed = Date.parse(String(value));
  return Number.isNaN(parsed) ? 0 : parsed;
}

function ThinkingItem(props: {
  message: ChatThinkingMessage;
  open: boolean;
  onToggle: (open: boolean) => void;
}) {
  const {t} = useUiI18n();
  const [copied, setCopied] = createSignal(false);
  let timer: ReturnType<typeof setTimeout> | undefined;

  onCleanup(() => {
    if (timer) clearTimeout(timer);
  });

  const copy = async () => {
    if (!await copyText(props.message.content)) return;
    setCopied(true);
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => setCopied(false), 1500);
  };

  return (
    <details
      ref={(el) => syncDetailsOpen(el, props.open)}
      class="group/thinking-item"
      prop:open={props.open}
      onToggle={(e) => {
        const nextOpen = (e.currentTarget as HTMLDetailsElement).open;
        if (nextOpen !== props.open) {
          props.onToggle(nextOpen);
        }
      }}
    >
      <summary class="flex cursor-pointer list-none select-none items-center gap-2 px-2 py-1.5 text-[12px] text-slate-500 outline-none transition focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-400 [&::-webkit-details-marker]:hidden">
        <span class="h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" aria-hidden="true" />
        <span class="min-w-0 truncate">{t("chat.thinking", "思考过程")}</span>
        <SummaryArrow class="h-4 w-4 group-open/thinking-item:rotate-90" />
      </summary>

      <div class="relative">
        <button
          type="button"
          onClick={copy}
          aria-label={copied() ? t("chat.copied", "已复制") : t("chat.copyToolContent", "复制工具内容")}
          title={copied() ? t("chat.copied", "已复制") : t("chat.copyToolContent", "复制工具内容")}
          class="absolute right-2 top-2 z-10 grid h-6 w-6 place-items-center rounded bg-white/90 text-slate-400 outline-none transition hover:text-slate-600 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:bg-slate-900/90 dark:text-slate-500 dark:hover:text-slate-300"
        >
          {copied()
            ? <CheckIcon class="h-3.5 w-3.5 text-emerald-500"/>
            : <CopyIcon class="h-3.5 w-3.5"/>}
        </button>
        <div
          class="mb-2 max-h-[30vh] overflow-auto rounded-md bg-amber-50/70 p-2 text-[11px] leading-5 text-slate-700 dark:bg-amber-500/10 dark:text-slate-200">
          <pre class="m-0 whitespace-pre-wrap break-words font-mono">{props.message.content}</pre>
        </div>
      </div>
    </details>
  );
}

/** 工具执行列表：工具状态、内容、结果与审批操作。 */
export function ChatToolList(props: ChatToolListProps) {
  const {t} = useUiI18n();
  const [tick, setTick] = createSignal(0);

  const scope = () => props.scopeKey || DEFAULT_SCOPE;

  const notifyLayoutChange = () => {
    requestAnimationFrame(() => {
      props.onLayoutChange?.();
    });
  };

  const isBlockOpen = () => {
    tick();
    return blockOpenBuckets.get(scope()) ?? props.defaultBlockOpen ?? false;
  };

  const setBlockOpen = (open: boolean) => {
    blockOpenBuckets.set(scope(), open);
    setTick((n) => n + 1);
    notifyLayoutChange();
  };

  const isToolOpen = (toolId: string) => {
    tick();
    return getBucket(expandedToolBuckets, scope()).has(toolId);
  };

  const setToolOpen = (toolId: string, open: boolean) => {
    const bucket = getBucket(expandedToolBuckets, scope());
    if (open) bucket.add(toolId);
    else bucket.delete(toolId);
    setTick((n) => n + 1);
    notifyLayoutChange();
  };

  const isThinkingOpen = (messageId: string) => {
    tick();
    return getBucket(expandedThinkingBuckets, scope()).has(messageId);
  };

  const setThinkingOpen = (messageId: string, open: boolean) => {
    const bucket = getBucket(expandedThinkingBuckets, scope());
    if (open) bucket.add(messageId);
    else bucket.delete(messageId);
    setTick((n) => n + 1);
    notifyLayoutChange();
  };

  const entries = createMemo(() => {
    const tools = (props.tools ?? []).map((tool) => ({
      kind: "tool" as const,
      tool,
      created: tool.created,
    }));
    const thinking = (props.thinkingMessages ?? []).map((message) => ({
      kind: "thinking" as const,
      message,
      created: message.created,
    }));
    return [...tools, ...thinking].sort(
      (left, right) => createdTime(left.created) - createdTime(right.created),
    );
  });

  return (
    <Show when={
      Boolean(props.currentTool)
      || (props.tools?.length ?? 0) > 0
      || (props.thinkingMessages?.length ?? 0) > 0
    }>
      <details
        ref={(el) => syncDetailsOpen(el, isBlockOpen())}
        prop:open={isBlockOpen()}
        onToggle={(e) => {
          const nextOpen = (e.currentTarget as HTMLDetailsElement).open;
          if (nextOpen !== isBlockOpen()) {
            setBlockOpen(nextOpen);
          }
        }}
        class="group/tool-block w-full min-w-0 open:border-b open:border-slate-200 dark:open:border-slate-700"
      >
        <summary class="flex cursor-pointer list-none select-none items-center gap-2 px-0 py-1.5 text-[12px] text-slate-500 outline-none transition focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-400 [&::-webkit-details-marker]:hidden">
          <span>{t("chat.executingTool", "处理过程")}</span>
          <Show when={props.currentTool}>
            <span class="min-w-0 truncate font-medium text-slate-600 dark:text-slate-300">
              {props.currentTool}
              <span class="ml-1 text-slate-400 dark:text-slate-500">
                {t("chat.running", "运行中")}
              </span>
            </span>
          </Show>
          <SummaryArrow class="h-4 w-4 group-open/tool-block:rotate-90" />
        </summary>
        <Show when={entries().length > 0}>
          <div class="max-h-[50vh] overflow-y-auto p-2">
            <For each={entries()}>
              {(entry) => entry.kind === "tool"
                ? (
                  <ToolItem
                    tool={entry.tool}
                    open={isToolOpen(entry.tool.id)}
                    onToggle={(open) => setToolOpen(entry.tool.id, open)}
                    maxHeightClass={props.toolContentMaxHeightClass ?? "max-h-[20vh]"}
                    resultMaxHeightClass={props.toolResultMaxHeightClass ?? "max-h-[20vh]"}
                  />
                )
                : (
                  <ThinkingItem
                    message={entry.message}
                    open={isThinkingOpen(entry.message.id)}
                    onToggle={(open) => setThinkingOpen(entry.message.id, open)}
                  />
                )}
            </For>
          </div>
        </Show>
      </details>
    </Show>
  );
}
