import {For, createSignal} from "solid-js";
import type {WorkspaceResponse} from "@loong/web-api";
import {useLocaleContext} from "../../../context/LocaleContext";
import {useRightPanelContext} from "../../../context/RightPanelContext";
import {emitOpenDirectoryBrowser} from "../../../event-bus";
import {PLUGINS, type PluginDefinition} from "../../plugins";
import {WorkspacePickerDialog} from "./WorkspacePickerDialog";

/** 右侧栏插件面板；后续插件只需加入 plugins 列表。 */
export function PluginPanel() {
  const {t} = useLocaleContext();
  const {openPluginFunc} = useRightPanelContext();
  const [pickerOpen, setPickerOpen] = createSignal(false);
  const [pendingAction, setPendingAction] = createSignal<"directory" | "web-auto" | null>(null);

  const selectPlugin = (plugin: PluginDefinition) => {
    if (plugin.action === "workspace-directory") {
      setPendingAction("directory");
      setPickerOpen(true);
    }
    if (plugin.action === "web-auto") {
      setPendingAction("web-auto");
      setPickerOpen(true);
    }
  };

  const selectWorkspace = (workspace: WorkspaceResponse) => {
    if (pendingAction() === "web-auto") {
      openPluginFunc("web-auto", workspace);
    } else {
      emitOpenDirectoryBrowser(workspace);
    }
    setPendingAction(null);
  };

  return (
    <div class="flex min-h-0 flex-1 items-center justify-center overflow-y-auto p-4">
      <div class="grid w-full max-w-[240px] gap-2">
        <For each={PLUGINS}>
          {(plugin) => (
            <button
              type="button"
              onClick={() => selectPlugin(plugin)}
              class="group flex w-full min-w-0 items-center gap-3 rounded-xl border border-slate-200 bg-white/70 px-3 py-3 text-left outline-none transition hover:border-indigo-300 hover:bg-indigo-50/60 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:border-slate-700 dark:bg-slate-900/50 dark:hover:border-indigo-500/40 dark:hover:bg-indigo-500/10"
            >
              <span class="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-indigo-50 text-indigo-500 transition group-hover:bg-indigo-100 dark:bg-indigo-500/10 dark:text-indigo-300 dark:group-hover:bg-indigo-500/20">
                {plugin.icon({class: "h-4 w-4"})}
              </span>
              <span class="grid min-w-0 gap-0.5">
                <span class="truncate text-[13px] font-medium text-slate-700 dark:text-slate-200">
                  {t(plugin.titleKey, plugin.titleFallback)}
                </span>
                <span class="line-clamp-2 text-[11px] leading-4 text-slate-400 dark:text-slate-500">
                  {t(plugin.descriptionKey, plugin.descriptionFallback)}
                </span>
              </span>
            </button>
          )}
        </For>
      </div>

      <WorkspacePickerDialog
        open={pickerOpen()}
        onOpenChange={(open) => {
          setPickerOpen(open);
          if (!open) setPendingAction(null);
        }}
        onSelect={selectWorkspace}
      />
    </div>
  );
}
