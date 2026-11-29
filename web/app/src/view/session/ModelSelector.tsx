import {createSignal, For, Match, Show, Switch} from "solid-js";
import {createEventListener} from "@solid-primitives/event-listener";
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
  const [open, setOpen] = createSignal(false);
  const [manageView, setManageView] = createSignal(false);
  const [manageLeaving, setManageLeaving] = createSignal(false);
  const [thinkingOpen, setThinkingOpen] = createSignal(false);
  let contentRef: HTMLDivElement | undefined;
  let triggerRef: HTMLButtonElement | undefined;
  let thinkingRef: HTMLDivElement | undefined;

  const currentProvider = () => props.providers.find((item) => item.provider === props.provider)
    ?? props.providers[0];
  const currentModel = () => currentProvider()?.models.find((item) => item.model === props.model)
    ?? currentProvider()?.models[0];
  const modelText = () => [
    currentProvider()?.provider_alias || currentProvider()?.provider_name,
    currentModel()?.model,
  ].filter(Boolean).join("/") || t("chat.modelPlaceholder", "供应商/模型");
  const thinkingLevels = () => currentModel()?.thinking_levels ?? [];
  const thinkingLabel = () => props.thinkingLevel || thinkingLevels()[0] || "";

  createEventListener(
    () => open() ? document : undefined,
    "pointerdown",
    (event) => {
      const target = event.target as Node;
      if (contentRef?.contains(target) || triggerRef?.contains(target)) return;
      setOpen(false);
    },
    {capture: true},
  );

  createEventListener(
    () => thinkingOpen() ? document : undefined,
    "pointerdown",
    (event) => {
      if (thinkingRef?.contains(event.target as Node)) return;
      setThinkingOpen(false);
    },
    {capture: true},
  );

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
    <>
      <div class="flex min-w-0 items-center gap-1">
        <button
          ref={triggerRef}
          type="button"
          onClick={() => setOpen((value) => !value)}
          aria-label={modelText()}
          aria-haspopup="dialog"
          aria-expanded={open() ? "true" : "false"}
          title={modelText()}
          class="inline-flex h-9 max-w-100 min-w-0 items-center gap-1 rounded-lg px-2 text-[11px] text-slate-500 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
        >
          <span class="truncate">{modelText()}</span>
          <span class="shrink-0 text-[9px] opacity-60" aria-hidden="true">▾</span>
        </button>

        <Show when={thinkingLevels().length}>
          <div ref={thinkingRef} class="relative shrink-0">
            <button
              type="button"
              onClick={() => setThinkingOpen((value) => !value)}
              aria-label={thinkingLabel()}
              aria-haspopup="menu"
              aria-expanded={thinkingOpen() ? "true" : "false"}
              title={thinkingLabel()}
              class="inline-flex h-9 shrink-0 items-center gap-1 rounded-lg px-2 text-[11px] text-slate-500 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            >
              {thinkingLabel()}
              <span class="text-[9px] opacity-60" aria-hidden="true">▾</span>
            </button>
            <Show when={thinkingOpen()}>
              <div
                class="fixed inset-0 z-[55]"
                aria-hidden="true"
                onClick={() => setThinkingOpen(false)}
              />
              <div
                role="menu"
                class="absolute bottom-full left-1/2 z-[60] mb-1 w-24 -translate-x-1/2 rounded-lg border border-slate-200 bg-white p-1 shadow-lg dark:border-slate-700 dark:bg-slate-900"
              >
                <For each={thinkingLevels()}>
                  {(level) => (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        props.onThinkingSelect(level);
                        setThinkingOpen(false);
                      }}
                      class="flex h-8 w-full items-center justify-between rounded-md px-2 text-left text-[12px] text-slate-600 outline-none transition hover:bg-slate-100 focus-visible:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                    >
                      <span>{level}</span>
                      <Show when={thinkingLabel() === level}>
                        <span class="text-indigo-500" aria-hidden="true">✓</span>
                      </Show>
                    </button>
                  )}
                </For>
              </div>
            </Show>
          </div>
        </Show>
      </div>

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
    </>
  );
}
