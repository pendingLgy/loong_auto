import {createSignal, For, onCleanup, Show} from "solid-js";
import {Dialog} from "@kobalte/core/dialog";
import type {ProviderProps} from "@loong/ui";

import {useLocaleContext} from "../../context/LocaleContext";

export interface ModelSelectorProps {
  providers: ProviderProps[];
  provider: string;
  model: string;
  thinkingLevel: string;
  onModelSelect: (provider: string, model: string, levels: string[]) => void;
  onThinkingSelect: (level: string) => void;
}

/** 挂载在 ChatPromptInput.model_view 上的模型选择弹窗。 */
export function ModelSelector(props: ModelSelectorProps) {
  const {t} = useLocaleContext();
  const [open, setOpen] = createSignal(true);
  const [query, setQuery] = createSignal("");
  const [hoveredModel, setHoveredModel] = createSignal<{
    provider: string;
    model: string;
    levels: string[];
  } | null>(null);
  const [hoveredTop, setHoveredTop] = createSignal(0);
  let clearTimer: ReturnType<typeof setTimeout> | undefined;
  let contentRef: HTMLDivElement | undefined;

  const thinkingLevels = () => hoveredModel()?.levels ?? [];
  const isHoveredModel = (provider: string, model: string) =>
    hoveredModel()?.provider === provider && hoveredModel()?.model === model;
  const hoveredIsSelected = () => isHoveredModel(props.provider, props.model);
  const matches = (model: string) =>
    !query().trim() || model.toLowerCase().includes(query().trim().toLowerCase());

  const showThinking = (
    element: HTMLElement,
    model: { provider: string; model: string; levels: string[] },
  ) => {
    const rect = element.getBoundingClientRect();
    const contentTop = contentRef?.getBoundingClientRect().top ?? 0;
    setHoveredTop(rect.top + rect.height / 2 - contentTop);
    setHoveredModel(model);
  };

  const keepThinking = () => {
    if (clearTimer) clearTimeout(clearTimer);
  };

  const scheduleHideThinking = () => {
    if (clearTimer) clearTimeout(clearTimer);
    clearTimer = setTimeout(() => setHoveredModel(null), 120);
  };

  onCleanup(() => {
    if (clearTimer) clearTimeout(clearTimer);
  });

  return (
    <Dialog open={open()} onOpenChange={setOpen} modal>
      <Dialog.Portal>
        <Dialog.Overlay class="fixed inset-0 z-[90] bg-slate-950/50 backdrop-blur-sm"/>
        <Dialog.Content
          ref={contentRef}
          class="fixed left-1/2 top-1/2 z-[90] flex max-h-[75vh] w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 -translate-y-1/2 flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-xl outline-none dark:border-slate-700 dark:bg-slate-900"
          onClick={(event: MouseEvent) => event.stopPropagation()}
          onPointerDown={(event: PointerEvent) => event.stopPropagation()}
        >
          <div class="flex shrink-0 items-start justify-between gap-3">
            <div class="grid gap-1">
              <Dialog.Title class="m-0 text-base font-semibold text-slate-900 dark:text-slate-100">
                {t("model.selectTitle", "选择模型")}
              </Dialog.Title>
              <Dialog.Description class="m-0 text-[12px] text-slate-500 dark:text-slate-400">
                {t("model.selectDescription", "搜索并选择模型，支持 thinking 的模型可继续选择等级。")}
              </Dialog.Description>
            </div>
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label={t("common.close", "关闭")}
              title={t("common.close", "关闭")}
              class="grid h-8 w-8 shrink-0 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            >
              ✕
            </button>
          </div>

          <input
            autofocus
            value={query()}
            onInput={(event) => setQuery(event.currentTarget.value)}
            placeholder={t("model.search", "搜索模型…")}
            aria-label={t("model.search", "搜索模型…")}
            class="mt-3 h-9 w-full shrink-0 rounded-lg border border-slate-200 bg-transparent px-3 text-[13px] text-slate-700 outline-none placeholder:text-slate-400 focus:border-indigo-400 dark:border-slate-700 dark:text-slate-200"
          />

          <div
            class="mt-3 min-h-0 flex-1 overflow-y-auto pr-1"
            onPointerLeave={scheduleHideThinking}
            onScroll={scheduleHideThinking}
          >
            <For each={props.providers}>
              {(item) => {
                const options = () => item.models.filter((option) => matches(option.model));
                return (
                  <Show when={options().length}>
                    <div class="grid gap-0.5">
                      <p
                        class="m-0 px-2 py-1 text-[10px] font-medium uppercase tracking-[0.08em] text-slate-400 dark:text-slate-500">
                        {item.provider_alias}
                      </p>
                      <For each={options()}>
                        {(option) => (
                          <button
                            type="button"
                            onClick={() => {
                              keepThinking();
                              setHoveredModel({
                                provider: item.provider,
                                model: option.model,
                                levels: option.thinking_levels,
                              });
                              props.onModelSelect(
                                item.provider,
                                option.model,
                                option.thinking_levels,
                              );
                              if (!option.thinking_levels.length) setOpen(false);
                            }}
                            onPointerEnter={(event) => {
                              keepThinking();
                              showThinking(event.currentTarget, {
                                provider: item.provider,
                                model: option.model,
                                levels: option.thinking_levels,
                              });
                            }}
                            onFocus={(event) => showThinking(event.currentTarget, {
                              provider: item.provider,
                              model: option.model,
                              levels: option.thinking_levels,
                            })}
                            class={`flex h-9 w-full items-center justify-between rounded-md px-2 text-left text-[13px] outline-none transition ${
                              isHoveredModel(item.provider, option.model)
                                ? "bg-slate-100 dark:bg-slate-800"
                                : "text-slate-600 hover:bg-slate-100 focus-visible:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                            }`}
                          >
                            <span class="min-w-0 truncate">{option.model}</span>
                            <Show
                              when={props.provider === item.provider && props.model === option.model}>
                              <span class="shrink-0 text-indigo-500" aria-hidden="true">✓</span>
                            </Show>
                          </button>
                        )}
                      </For>
                    </div>
                  </Show>
                );
              }}
            </For>
          </div>

          <Show when={thinkingLevels().length}>
            <div
              class="absolute left-full top-0 z-[95] ml-2 flex w-32 -translate-y-1/2 flex-col rounded-lg border border-slate-200 bg-white p-2 shadow-xl dark:border-slate-700 dark:bg-slate-900"
              style={{top: `${hoveredTop()}px`}}
              onPointerEnter={keepThinking}
              onPointerLeave={scheduleHideThinking}
            >
              <p
                class="m-0 px-1 pb-1 text-[10px] font-medium uppercase tracking-[0.08em] text-slate-400 dark:text-slate-500">
                {t("model.thinkingLevels", "Thinking")}
              </p>
              <For each={thinkingLevels()}>
                {(level) => (
                  <button
                    type="button"
                    onClick={() => {
                      const target = hoveredModel();
                      if (!target) return;
                      props.onModelSelect(target.provider, target.model, target.levels);
                      props.onThinkingSelect(level);
                      setOpen(false);
                    }}
                    class="flex h-8 w-full items-center justify-between rounded-md px-2 text-left text-[12px] text-slate-600 outline-none transition hover:bg-slate-100 focus-visible:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                  >
                    <span>{level}</span>
                    <Show when={hoveredIsSelected() && props.thinkingLevel === level}>
                      <span class="text-indigo-500" aria-hidden="true">✓</span>
                    </Show>
                  </button>
                )}
              </For>
            </div>
          </Show>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog>
  );
}
