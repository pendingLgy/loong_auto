import {For, Show, createSignal, onCleanup} from "solid-js";
import type {ProviderProps} from "@loong/ui";

import {useLocaleContext} from "../../context/LocaleContext";

export interface ModelListPanelProps {
  providers: ProviderProps[];
  provider: string;
  model: string;
  thinkingLevel: string;
  contentTop: () => number;
  onModelSelect: (provider: string, model: string, levels: string[]) => void;
  onThinkingSelect: (level: string) => void;
  onClose: () => void;
}

/** 模型选择块：搜索、模型列表与 thinking 等级。 */
export function ModelListPanel(props: ModelListPanelProps) {
  const {t} = useLocaleContext();
  const [query, setQuery] = createSignal("");
  const [hoveredModel, setHoveredModel] = createSignal<{
    provider: string;
    model: string;
    levels: string[];
  } | null>(null);
  const [hoveredTop, setHoveredTop] = createSignal(0);
  let clearTimer: ReturnType<typeof setTimeout> | undefined;

  const thinkingLevels = () => hoveredModel()?.levels ?? [];
  const isHoveredModel = (provider: string, model: string) =>
    hoveredModel()?.provider === provider && hoveredModel()?.model === model;
  const hoveredIsSelected = () => isHoveredModel(props.provider, props.model);
  const matches = (model: string) =>
    !query().trim() || model.toLowerCase().includes(query().trim().toLowerCase());

  const showThinking = (
    element: HTMLElement,
    model: {provider: string; model: string; levels: string[]},
  ) => {
    const rect = element.getBoundingClientRect();
    setHoveredTop(rect.top + rect.height / 2 - props.contentTop());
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
    <>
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
                  <p class="m-0 px-2 py-1 text-[10px] font-medium uppercase tracking-[0.08em] text-slate-400 dark:text-slate-500">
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
                          if (!option.thinking_levels.length) props.onClose();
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
                        <Show when={props.provider === item.provider && props.model === option.model}>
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
          <p class="m-0 px-1 pb-1 text-[10px] font-medium uppercase tracking-[0.08em] text-slate-400 dark:text-slate-500">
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
                  props.onClose();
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
    </>
  );
}
