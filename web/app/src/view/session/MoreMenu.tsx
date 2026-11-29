import {Show, createSignal} from "solid-js";
import {createEventListener} from "@solid-primitives/event-listener";

import {PlusIcon} from "../../assets/icons/PlusIcon";
import {useLocaleContext} from "../../context/LocaleContext";

export interface MoreMenuProps {
  onFiles?: (files: File[]) => void;
}

/** 输入区更多操作菜单。 */
export function MoreMenu(props: MoreMenuProps) {
  const {t} = useLocaleContext();
  const [open, setOpen] = createSignal(false);
  let root: HTMLDivElement | undefined;
  let fileInput: HTMLInputElement | undefined;

  createEventListener(
    () => open() ? document : undefined,
    "pointerdown",
    (event) => {
      if (root?.contains(event.target as Node)) return;
      setOpen(false);
    },
    {capture: true},
  );

  return (
    <div ref={root} class="relative min-w-0">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-label={t("common.more", "更多")}
        aria-haspopup="menu"
        aria-expanded={open() ? "true" : "false"}
        title={t("common.more", "更多")}
        class="grid h-9 w-9 shrink-0 place-items-center rounded-lg text-slate-500 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
      >
        <PlusIcon class={`h-4 w-4 transition-transform ${open() ? "rotate-45" : ""}`} />
      </button>

      <Show when={open()}>
        <div
          class="fixed inset-0 z-[55]"
          aria-hidden="true"
          onClick={() => setOpen(false)}
        />
        <div
          role="menu"
          class="absolute bottom-full left-0 z-[60] mb-2 min-w-40 rounded-lg border border-slate-200 bg-white p-1 shadow-lg dark:border-slate-700 dark:bg-slate-900"
        >
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setOpen(false);
              fileInput?.click();
            }}
            class="flex h-8 w-full items-center rounded-md px-2 text-left text-[12px] text-slate-600 outline-none transition hover:bg-slate-100 focus-visible:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            {t("chat.addAttachment", "添加附件")}
          </button>
        </div>
      </Show>

      <input
        ref={fileInput}
        type="file"
        multiple
        class="hidden"
        onChange={(event) => {
          const files = Array.from(event.currentTarget.files ?? []);
          event.currentTarget.value = "";
          if (files.length) props.onFiles?.(files);
        }}
      />
    </div>
  );
}
