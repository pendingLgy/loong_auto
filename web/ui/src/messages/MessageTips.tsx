import {Show, createEffect, createSignal, onCleanup} from "solid-js";

import {CloseIcon} from "../assets/icons";
import {useUiI18n} from "../i18n";

export type MessageTipsType =
  | "default"
  | "primary"
  | "info"
  | "success"
  | "warning"
  | "error";

export interface MessageTipsProps {
  /** 消息类型，默认 default。 */
  type?: MessageTipsType;
  /** 消息内容。 */
  message: string;
  /** 自动关闭时间，单位毫秒；小于等于 0 时不自动关闭。 */
  duration?: number;
  /** 展示方式，默认作为弹出框显示。 */
  placement?: "popup" | "inline";
  /** 自动关闭或点击关闭按钮时触发。 */
  onClose?: () => void;
  class?: string;
}

const styles: Record<MessageTipsType, {root: string; dot: string}> = {
  default: {
    root: "border-slate-200 bg-white text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200",
    dot: "bg-slate-400 dark:bg-slate-500",
  },
  primary: {
    root: "border-indigo-200 bg-indigo-50 text-indigo-700 dark:border-indigo-500/30 dark:bg-indigo-500/10 dark:text-indigo-300",
    dot: "bg-indigo-500",
  },
  info: {
    root: "border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-500/30 dark:bg-sky-500/10 dark:text-sky-300",
    dot: "bg-sky-500",
  },
  success: {
    root: "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300",
    dot: "bg-emerald-500",
  },
  warning: {
    root: "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-300",
    dot: "bg-amber-500",
  },
  error: {
    root: "border-red-200 bg-red-50 text-red-700 dark:border-red-500/30 dark:bg-red-500/10 dark:text-red-300",
    dot: "bg-red-500",
  },
};

/** 消息提示：支持多种状态、自动关闭与关闭事件。 */
export function MessageTips(props: MessageTipsProps) {
  const {t} = useUiI18n();
  const [visible, setVisible] = createSignal(true);
  const type = () => props.type ?? "default";
  const current = () => styles[type()];
  const popup = () => (props.placement ?? "popup") === "popup";

  const close = () => {
    setVisible(false);
    props.onClose?.();
  };

  createEffect(
    () => [props.message, props.duration] as const,
    () => {
      setVisible(true);
      const duration = props.duration ?? 3000;
      if (duration <= 0) return;
      const timer = setTimeout(close, duration);
      onCleanup(() => clearTimeout(timer));
    },
  );

  return (
    <Show when={visible()}>
    <div
      role={type() === "error" ? "alert" : "status"}
      aria-live={type() === "error" ? "assertive" : "polite"}
      class={`flex items-start gap-2 rounded-lg border px-3 py-2 text-[12px] shadow-lg ${popup() ? "fixed left-1/2 top-4 z-[200] w-fit max-w-[calc(100vw-2rem)] -translate-x-1/2" : "w-fit max-w-full"} ${current().root} ${props.class ?? ""}`}
    >
      <span
        aria-hidden="true"
        class={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${current().dot}`}
      />
      <p class="m-0 min-w-0 flex-1 whitespace-normal break-words leading-5">{props.message}</p>
      <Show when={props.onClose}>
        <button
          type="button"
          onClick={close}
          aria-label={t("common.close", "关闭")}
          title={t("common.close", "关闭")}
          class="mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded text-current opacity-50 outline-none transition hover:opacity-100 focus-visible:ring-2 focus-visible:ring-current/40"
        >
          <CloseIcon class="h-3 w-3" />
        </button>
      </Show>
    </div>
    </Show>
  );
}
