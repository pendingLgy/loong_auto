import {createSignal, Match, Show, Switch} from "solid-js";
import {Dialog} from "@kobalte/core/dialog";
import type {ProviderProps} from "@loong/ui";

import {ChevronLeftIcon} from "../../assets/icons/ChevronLeftIcon";
import {CloseIcon} from "../../assets/icons/CloseIcon";
import {OperationIcon} from "../../assets/icons/OperationIcon";
import {useLocaleContext} from "../../context/LocaleContext";
import {ModelListPanel} from "./ModelListPanel";
import {ModelManagementPanel} from "./ModelManagementPanel";

export interface ModelSelectorProps {
  providers: ProviderProps[];
  provider: string;
  model: string;
  thinkingLevel: string;
  onModelSelect: (provider: string, model: string, levels: string[]) => void;
  onThinkingSelect: (level: string) => void;
  onProvidersRefresh?: () => void;
}

/** 挂载在 ChatPromptInput.model_view 上的模型选择弹窗。 */
export function ModelSelector(props: ModelSelectorProps) {
  const {t} = useLocaleContext();
  const [open, setOpen] = createSignal(true);
  const [manageView, setManageView] = createSignal(false);
  const [manageLeaving, setManageLeaving] = createSignal(false);
  let contentRef: HTMLDivElement | undefined;

  const openManagement = () => {
    setManageLeaving(false);
    setManageView(true);
  };

  const backToModels = () => {
    if (manageLeaving()) return;
    setManageLeaving(true);
    setTimeout(() => {
      setManageView(false);
      setManageLeaving(false);
    }, 200);
  };

  const close = () => {
    setManageView(false);
    setOpen(false);
  };

  return (
    <Dialog open={open()} onOpenChange={setOpen} modal>
      <Dialog.Portal>
        <Dialog.Overlay class="fixed inset-0 z-[90] bg-slate-950/50 backdrop-blur-sm" />
        <Dialog.Content
          ref={contentRef}
          class={`fixed left-1/2 top-1/2 z-[90] flex max-h-[75vh] w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 -translate-y-1/2 flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-xl outline-none dark:border-slate-700 dark:bg-slate-900 ${
            manageView() ? "overflow-hidden" : ""
          }`}
          onClick={(event: MouseEvent) => event.stopPropagation()}
          onPointerDown={(event: PointerEvent) => event.stopPropagation()}
        >
          <div class="flex shrink-0 items-start justify-between gap-3">
            <Show
              when={manageView()}
              fallback={(
                <div class="grid gap-1">
                  <Dialog.Title class="m-0 text-base font-semibold text-slate-900 dark:text-slate-100">
                    {t("model.selectTitle", "选择模型")}
                  </Dialog.Title>
                  <Dialog.Description class="m-0 text-[12px] text-slate-500 dark:text-slate-400">
                    {t("model.selectDescription", "搜索并选择模型，支持 thinking 的模型可继续选择等级。")}
                  </Dialog.Description>
                </div>
              )}
            >
              <div class="flex min-w-0 items-start gap-1">
                <button
                  type="button"
                  onClick={backToModels}
                  aria-label={t("common.back", "返回")}
                  title={t("common.back", "返回")}
                  class="grid h-8 w-8 shrink-0 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                >
                  <ChevronLeftIcon class="h-4 w-4" />
                </button>
                <div class="grid gap-1">
                  <Dialog.Title class="m-0 text-base font-semibold text-slate-900 dark:text-slate-100">
                    {t("model.manageTitle", "模型管理")}
                  </Dialog.Title>
                  <Dialog.Description class="m-0 text-[12px] text-slate-500 dark:text-slate-400">
                    {t("model.manageDescription", "启用或停用供应商支持的模型。")}
                  </Dialog.Description>
                </div>
              </div>
            </Show>

            <div class="flex shrink-0 items-center gap-1">
              <Show when={!manageView()}>
                <button
                  type="button"
                  onClick={openManagement}
                  aria-label={t("model.manageTitle", "模型管理")}
                  title={t("model.manageTitle", "模型管理")}
                  class="grid h-8 w-8 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                >
                  <OperationIcon class="h-4 w-4" />
                </button>
              </Show>

              <Show when={manageView()}>
                <button
                  type="button"
                  onClick={close}
                  aria-label={t("common.close", "关闭")}
                  title={t("common.close", "关闭")}
                  class="grid h-8 w-8 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                >
                  <CloseIcon class="h-4 w-4" />
                </button>
              </Show>

            </div>
          </div>

          <Switch>
            <Match when={!manageView()}>
              <ModelListPanel
                providers={props.providers}
                provider={props.provider}
                model={props.model}
                thinkingLevel={props.thinkingLevel}
                contentTop={() => contentRef?.getBoundingClientRect().top ?? 0}
                onModelSelect={props.onModelSelect}
                onThinkingSelect={props.onThinkingSelect}
                onClose={close}
              />
            </Match>
            <Match when={manageView()}>
              <ModelManagementPanel
                onBack={backToModels}
                onSaved={() => props.onProvidersRefresh?.()}
                leaving={manageLeaving()}
              />
            </Match>
          </Switch>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog>
  );
}
