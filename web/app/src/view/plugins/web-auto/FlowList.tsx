import {For, Show} from "solid-js";
import type {WorkspaceResponse} from "@loong/web-api";
import {useLocaleContext} from "../../../context/LocaleContext";
import type {WebAutoProject} from "./types";

export interface FlowListProps {
  workspace: WorkspaceResponse;
  flows: WebAutoProject[];
  onCreate: () => void;
  onOpen: (id: string) => void;
  onDelete: (id: string) => void;
  fullscreen?: boolean;
  onToggleFullscreen?: () => void;
}

export function FlowList(props: FlowListProps) {
  const {t} = useLocaleContext();
  const flowTitle = (flow: WebAutoProject) => flow.draft.flow.flow_name?.trim() || flow.manifest.name || flow.manifest.id;

  return (
    <div class="flex min-h-0 flex-1 flex-col">
      <header class="flex shrink-0 flex-wrap items-center gap-2 border-b border-slate-200 px-3 py-2 dark:border-slate-800">
        <div class="min-w-0 flex-1">
          <div class="text-[13px] font-semibold text-slate-700 dark:text-slate-200">
            {t("webAuto.title", "Web 自动化流程")}
          </div>
          <div class="truncate text-[10px] text-slate-400 dark:text-slate-500">
            {t("webAuto.flowList", "流程列表")} · {t("webAuto.workspace", "工作目录")}: {props.workspace.name?.trim() || props.workspace.path[0] || props.workspace.id}
          </div>
        </div>
        <Show when={props.onToggleFullscreen}>
          <button
            type="button"
            onClick={props.onToggleFullscreen}
            aria-label={props.fullscreen ? t("webAuto.exitFullscreen", "退出全屏") : t("webAuto.fullscreen", "全屏")}
            title={props.fullscreen ? t("webAuto.exitFullscreen", "退出全屏") : t("webAuto.fullscreen", "全屏")}
            class="grid h-7 w-7 place-items-center rounded-md border border-slate-200 text-[13px] text-slate-500 outline-none transition hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-indigo-500/30 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            {props.fullscreen ? "⤢" : "⛶"}
          </button>
        </Show>
        <button
          type="button"
          onClick={props.onCreate}
          class="inline-flex h-7 items-center rounded-md bg-indigo-500 px-2.5 text-[11px] font-medium text-white outline-none transition hover:bg-indigo-600 focus-visible:ring-2 focus-visible:ring-indigo-500/40"
        >
          + {t("webAuto.newFlow", "新建流程")}
        </button>
      </header>

      <div class="min-h-0 flex-1 overflow-y-auto p-3">
        <Show
          when={props.flows.length > 0}
          fallback={(
            <div class="grid gap-2 rounded-xl border border-dashed border-slate-200 p-5 text-center dark:border-slate-700">
              <p class="m-0 text-[12px] text-slate-400 dark:text-slate-500">{t("webAuto.noFlows", "暂无自动化流程")}</p>
              <p class="m-0 text-[11px] text-slate-400 dark:text-slate-500">{t("webAuto.createFirstFlow", "新建一个流程开始配置浏览器自动化。")}</p>
            </div>
          )}
        >
          <div class="grid gap-2">
            <For each={props.flows}>{(flow) => (
              <article class="group grid gap-2 rounded-xl border border-slate-200 bg-white/60 p-3 transition hover:border-indigo-300 dark:border-slate-700 dark:bg-slate-900/40 dark:hover:border-indigo-500/40">
                <div class="flex items-start gap-2">
                  <div class="min-w-0 flex-1">
                    <div class="truncate text-[12px] font-semibold text-slate-700 dark:text-slate-200">
                      {flowTitle(flow)}
                    </div>
                    <div class="truncate text-[10px] text-slate-400 dark:text-slate-500">
                      {flow.manifest.id} · {flow.draft.flow.nodes.length} nodes
                    </div>
                  </div>
                  <span class="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500 dark:bg-slate-800 dark:text-slate-400">
                    {flow.current ? `v${flow.current.version}` : t("webAuto.draftLabel", "草稿")}
                  </span>
                </div>
                <div class="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => props.onOpen(flow.manifest.id)}
                    class="inline-flex h-7 items-center rounded-md bg-indigo-500 px-2.5 text-[11px] font-medium text-white outline-none transition hover:bg-indigo-600 focus-visible:ring-2 focus-visible:ring-indigo-500/40"
                  >
                    {t("webAuto.openFlow", "配置流程")}
                  </button>
                  <button
                    type="button"
                    onClick={() => props.onDelete(flow.manifest.id)}
                    class="inline-flex h-7 items-center rounded-md border border-slate-200 px-2 text-[11px] text-red-500 outline-none transition hover:bg-red-50 focus-visible:ring-2 focus-visible:ring-red-500/30 dark:border-slate-700 dark:hover:bg-red-500/10"
                  >
                    {t("webAuto.deleteFlow", "删除")}
                  </button>
                  <span class="ml-auto truncate text-[10px] text-slate-400">
                    {flow.draft.meta.updated_at ? new Date(flow.draft.meta.updated_at).toLocaleString() : ""}
                  </span>
                </div>
              </article>
            )}</For>
          </div>
        </Show>
      </div>
    </div>
  );
}
