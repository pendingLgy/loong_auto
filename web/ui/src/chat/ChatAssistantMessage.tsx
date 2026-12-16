import {For, Show, createSignal, onCleanup} from "solid-js";
import type {JSX} from "@solidjs/web";

import {CheckIcon, CopyIcon, RetryIcon} from "../assets/icons";
import {useUiI18n} from "../i18n";
import {ChatMarkdown} from "./ChatMarkdown";
import {copyText} from "./copy";
import {dateTimeValue, formatMessageTime} from "./time";

export type {ChatTool} from "./ChatToolList";

export type ChatApprovalStatus = "approved" | "rejected";

export interface ChatApprovalFile {
  id: string;
  name: string;
  status?: ChatApprovalStatus;
}

export interface ChatAssistantMessageProps {
  content: string;
  createdAt: Date | string | number;
  /** 需要审核的文件操作授权列表。 */
  approvalFiles?: ChatApprovalFile[];
  /** 审核行中已处理文件，默认折叠。 */
  processedApprovalFiles?: ChatApprovalFile[];
  /** 待审核列表最大高度类，默认 max-h-40。 */
  approvalMaxHeightClass?: string;
  /** 已处理列表最大高度类，默认 max-h-32。 */
  processedMaxHeightClass?: string;
  onApproveFile?: (file: ChatApprovalFile) => void;
  onRejectFile?: (file: ChatApprovalFile) => void;
  onFileOpen?: (path: string) => void;
  onCopy?: () => void;
  onRetry?: () => undefined | void | Promise<void>;
}

/** 助手消息：工具执行内容、Markdown 内容与复制操作，整体左对齐。 */
export function ChatAssistantMessage(props: ChatAssistantMessageProps) {
  const {t} = useUiI18n();
  const [copied, setCopied] = createSignal(false);
  let timer: ReturnType<typeof setTimeout> | undefined;

  onCleanup(() => {
    if (timer) clearTimeout(timer);
  });

  const copy = async () => {
    if (!await copyText(props.content)) return;
    setCopied(true);
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => setCopied(false), 1500);
    props.onCopy?.();
  };

  return (
    <div class="flex w-full justify-start">
      <div class="flex w-full min-w-0 flex-col items-start gap-0">
        <div class="w-full min-w-0">
          <ChatMarkdown content={props.content} onFileOpen={props.onFileOpen} />
        </div>

        <div class="flex items-center gap-2 text-[11px] text-slate-400 dark:text-slate-500">
          <button
            type="button"
            onClick={copy}
            aria-label={copied() ? t("chat.copied", "已复制") : t("chat.copyMessage", "复制消息")}
            title={copied() ? t("chat.copied", "已复制") : t("chat.copyMessage", "复制消息")}
            class="grid h-6 w-6 place-items-center rounded text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-600 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-300"
          >
            {copied()
              ? <CheckIcon class="h-3.5 w-3.5 text-emerald-500" />
              : <CopyIcon class="h-3.5 w-3.5" />}
          </button>
          <Show when={props.onRetry}>
            <button
              type="button"
              onClick={() => props.onRetry?.()}
              aria-label={t("chat.retry", "重试")}
              title={t("chat.retry", "重试")}
              class="grid h-6 w-6 place-items-center rounded text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-600 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-300"
            >
              <RetryIcon class="h-3.5 w-3.5"/>
            </button>
          </Show>
          <time datetime={dateTimeValue(props.createdAt)}>
            {formatMessageTime(props.createdAt)}
          </time>
        </div>
      </div>
    </div>
  );
}
