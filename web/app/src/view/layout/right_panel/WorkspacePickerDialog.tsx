import {For, Show, createEffect, createSignal} from "solid-js";
import {Dialog} from "@kobalte/core/dialog";
import type {WorkspaceResponse} from "@loong/web-api";

import {useLocaleContext} from "../../../context/LocaleContext";
import {useServerContext} from "../../../context/ServerContext";
import {toErrorMessage} from "../../../runtime/http_client_wrap";

export interface WorkspacePickerDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSelect: (workspace: WorkspaceResponse) => void;
}

/** 工作区目录浏览插件的工作区选择弹框。 */
export function WorkspacePickerDialog(props: WorkspacePickerDialogProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
  const [workspaces, setWorkspaces] = createSignal<WorkspaceResponse[]>([]);
  const [selectedId, setSelectedId] = createSignal<string | null>(null);
  const [loading, setLoading] = createSignal(false);
  const [error, setError] = createSignal("");

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const result = await serverApiClient().workspace.list({page: 1, page_size: 100});
      const rows = result.rows ?? [];
      setWorkspaces(rows);
      setSelectedId(rows[0]?.id ?? null);
    } catch (reason) {
      setWorkspaces([]);
      setSelectedId(null);
      setError(toErrorMessage(reason));
    } finally {
      setLoading(false);
    }
  };

  createEffect(() => props.open, (open) => {
    if (open) void load();
  });

  const confirm = () => {
    const workspace = workspaces().find((item) => item.id === selectedId());
    if (!workspace) return;
    props.onSelect(workspace);
    props.onOpenChange(false);
  };

  return (
    <Dialog
      open={props.open}
      modal
      onOpenChange={(open) => {
        if (!open) props.onOpenChange(false);
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay class="fixed inset-0 z-[80] bg-slate-950/40 backdrop-blur-sm"/>
        <Dialog.Content
          class="fixed left-1/2 top-1/2 z-[80] flex max-h-[80vh] w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl outline-none dark:border-slate-700 dark:bg-slate-900"
        >
          <header class="flex items-center justify-between gap-3 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
            <Dialog.Title class="m-0 text-sm font-semibold text-slate-800 dark:text-slate-100">
              {t("files.plugin.selectWorkspace", "选择工作区")}
            </Dialog.Title>
            <Dialog.CloseButton
              aria-label={t("files.plugin.close", "关闭")}
              title={t("files.plugin.close", "关闭")}
              class="grid h-7 w-7 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            >
              ✕
            </Dialog.CloseButton>
          </header>

          <div class="min-h-0 flex-1 overflow-y-auto p-2">
            <Show when={loading()}>
              <p class="m-0 px-2 py-3 text-[12px] text-slate-400">
                {t("files.plugin.loading", "加载工作区…")}
              </p>
            </Show>
            <Show when={error()}>
              <p role="alert" class="m-0 px-2 py-3 text-[12px] text-red-600 dark:text-red-400">
                {error()}
              </p>
            </Show>
            <Show when={!loading() && !error()}>
              <Show
                when={workspaces().length > 0}
                fallback={<p class="m-0 px-2 py-3 text-[12px] text-slate-400">
                  {t("files.plugin.empty", "暂无可选工作区")}
                </p>}
              >
                <ul class="m-0 grid list-none gap-1 p-0">
                  <For each={workspaces()}>
                    {(workspace) => (
                      <li>
                        <button
                          type="button"
                          onClick={() => setSelectedId(workspace.id)}
                          class={`flex w-full min-w-0 items-center gap-2 rounded-lg border px-3 py-2 text-left outline-none transition ${
                            selectedId() === workspace.id
                              ? "border-indigo-300 bg-indigo-50 dark:border-indigo-500/40 dark:bg-indigo-500/10"
                              : "border-slate-200 hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800"
                          }`}
                        >
                          <span class="min-w-0 flex-1">
                            <span class="block truncate text-[13px] text-slate-700 dark:text-slate-200">
                              {workspace.name?.trim() || workspace.path[0] || workspace.id}
                            </span>
                            <span class="block truncate text-[11px] text-slate-400 dark:text-slate-500">
                              {workspace.path[0] ?? ""}
                            </span>
                          </span>
                        </button>
                      </li>
                    )}
                  </For>
                </ul>
              </Show>
            </Show>
          </div>

          <footer class="flex shrink-0 justify-end gap-2 border-t border-slate-200 px-4 py-3 dark:border-slate-800">
            <Dialog.CloseButton class="h-9 rounded-lg border border-slate-300 px-3 text-[13px] font-medium text-slate-700 outline-none transition hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800">
              {t("files.plugin.cancel", "取消")}
            </Dialog.CloseButton>
            <button
              type="button"
              onClick={confirm}
              disabled={!selectedId()}
              class="h-9 rounded-lg bg-indigo-500 px-4 text-[13px] font-medium text-white outline-none transition hover:bg-indigo-600 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {t("files.plugin.confirm", "打开目录")}
            </button>
          </footer>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog>
  );
}
