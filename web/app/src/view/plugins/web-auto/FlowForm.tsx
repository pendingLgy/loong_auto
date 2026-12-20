import {createSignal} from "solid-js";
import type {WorkspaceResponse} from "@loong/web-api";
import {useLocaleContext} from "../../../context/LocaleContext";

export interface FlowFormProps {
  mode: "create" | "edit";
  initialName?: string;
  workspace: WorkspaceResponse;
  onSave: (name: string) => void;
  onCancel: () => void;
}

export function FlowForm(props: FlowFormProps) {
  const {t} = useLocaleContext();
  const [name, setName] = createSignal(props.initialName ?? "");
  const [error, setError] = createSignal("");

  const submit = (event: SubmitEvent) => {
    event.preventDefault();
    const value = name().trim();
    if (!value) {
      setError(t("webAuto.nameRequired", "流程名称不能为空"));
      return;
    }
    setError("");
    props.onSave(value);
  };

  return (
    <div class="flex min-h-0 flex-1 flex-col">
      <header class="shrink-0 border-b border-slate-200 px-3 py-2 dark:border-slate-800">
        <div class="text-[13px] font-semibold text-slate-700 dark:text-slate-200">
          {props.mode === "create"
            ? t("webAuto.createTitle", "新建自动化流程")
            : t("webAuto.editTitle", "编辑自动化流程")}
        </div>
        <div class="truncate text-[10px] text-slate-400 dark:text-slate-500">
          {t("webAuto.workspace", "工作目录")}: {props.workspace.name?.trim() || props.workspace.path[0] || props.workspace.id}
        </div>
      </header>

      <form class="grid gap-3 p-3" onSubmit={submit} novalidate>
        <label class="grid gap-1 text-[11px] text-slate-500 dark:text-slate-400">
          {t("webAuto.namePlaceholder", "流程名称")}
          <input
            autofocus
            aria-required="true"
            aria-invalid={error() ? "true" : "false"}
            aria-describedby={error() ? "web-auto-flow-name-error" : undefined}
            value={name()}
            onInput={(event) => {
              setName(event.currentTarget.value);
              if (error()) setError("");
            }}
            class={`h-9 rounded-md border bg-white px-2 text-[12px] text-slate-700 outline-none transition focus:ring-2 dark:bg-slate-950/50 dark:text-slate-200 ${
              error()
                ? "border-red-400 focus:border-red-400 focus:ring-red-500/20"
                : "border-slate-200 focus:border-indigo-400 focus:ring-indigo-500/20 dark:border-slate-700"
            }`}
          />
          <div class="min-h-4">
            {error() && (
              <span id="web-auto-flow-name-error" role="alert" class="text-[11px] text-red-500">
                {error()}
              </span>
            )}
          </div>
        </label>

        <div class="flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={props.onCancel}
            class="inline-flex h-8 items-center rounded-md border border-slate-200 px-3 text-[11px] text-slate-600 outline-none transition hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-indigo-500/30 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            {t("webAuto.cancel", "取消")}
          </button>
          <button
            type="submit"
            class="inline-flex h-8 items-center rounded-md bg-indigo-500 px-3 text-[11px] font-medium text-white outline-none transition hover:bg-indigo-600 focus-visible:ring-2 focus-visible:ring-indigo-500/40"
          >
            {t("webAuto.saveName", "保存")}
          </button>
        </div>
      </form>
    </div>
  );
}
