import {For, Show, createSignal, onSettled} from "solid-js";
import {Switch} from "@kobalte/core/switch";
import type {SupplierProviderModelsResponse} from "@loong/web-api";

import {useLocaleContext} from "../../context/LocaleContext";
import {useServerContext} from "../../context/ServerContext";
import {toErrorMessage} from "../../runtime/http_client_wrap";

export interface ModelManagementPanelProps {
  onBack: () => void;
  onSaved?: () => void;
  leaving?: boolean;
}

const modelKey = (provider: string, model: string) => `${provider}::${model}`;

/** 模型管理块：启用或停用供应商模型。 */
export function ModelManagementPanel(props: ModelManagementPanelProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
  const [providers, setProviders] = createSignal<SupplierProviderModelsResponse[]>([]);
  const [draft, setDraft] = createSignal<Record<string, boolean>>({});
  const [query, setQuery] = createSignal("");
  const [loading, setLoading] = createSignal(false);
  const [saving, setSaving] = createSignal(false);
  const [error, setError] = createSignal<string | null>(null);
  const [entered, setEntered] = createSignal(false);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await serverApiClient().supplierConfig.listModels();
      setProviders(result);
      const next: Record<string, boolean> = {};
      for (const provider of result) {
        for (const model of provider.models) {
          next[modelKey(provider.provider, model.model)] = model.enabled;
        }
      }
      setDraft(next);
    } catch (reason) {
      setError(toErrorMessage(reason));
    } finally {
      setLoading(false);
    }
  };

  onSettled(() => {
    requestAnimationFrame(() => setEntered(true));
    void load();
  });

  const matches = (provider: SupplierProviderModelsResponse, model: string) => {
    const value = query().trim().toLowerCase();
    if (!value) return true;
    return model.toLowerCase().includes(value)
      || (provider.alias || provider.provider).toLowerCase().includes(value)
      || provider.provider.toLowerCase().includes(value);
  };

  const isEnabled = (provider: SupplierProviderModelsResponse, model: string) => {
    const option = provider.models.find((item) => item.model === model);
    return draft()[modelKey(provider.provider, model)] ?? option?.enabled ?? false;
  };

  const toggle = (provider: SupplierProviderModelsResponse, model: string) => {
    const key = modelKey(provider.provider, model);
    setDraft((current) => ({...current, [key]: !isEnabled(provider, model)}));
  };

  const save = async () => {
    const changed = providers().flatMap((provider) =>
      provider.models
        .filter((model) => isEnabled(provider, model.model) !== model.enabled)
        .map((model) => ({
          provider: provider.provider,
          model: model.model,
          enabled: isEnabled(provider, model.model),
        })));
    if (changed.length === 0) {
      props.onBack();
      return;
    }

    setSaving(true);
    setError(null);
    try {
      const client = serverApiClient();
      await Promise.all(changed.map((item) => client.supplierConfig.saveOption(item)));
      props.onSaved?.();
      props.onBack();
    } catch (reason) {
      setError(toErrorMessage(reason));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div class={`flex min-h-0 w-full flex-1 flex-col transition-transform duration-200 ease-out ${entered() && !props.leaving ? "translate-x-0" : "translate-x-full"}`}>
      <input
        autofocus
        value={query()}
        onInput={(event) => setQuery(event.currentTarget.value)}
        placeholder={t("model.search", "搜索模型…")}
        aria-label={t("model.search", "搜索模型…")}
        class="mt-3 h-9 w-full shrink-0 rounded-lg border border-slate-200 bg-transparent px-3 text-[13px] text-slate-700 outline-none placeholder:text-slate-400 focus:border-indigo-400 dark:border-slate-700 dark:text-slate-200"
      />

      <div class="mt-3 min-h-0 flex-1 overflow-y-auto pr-1">
        <Show when={!loading()} fallback={(
          <p class="m-0 p-3 text-[12px] text-slate-400 dark:text-slate-500">
            {t("model.loading", "加载中…")}
          </p>
        )}>
          <Show
            when={providers().some((provider) =>
              provider.models.some((model) => matches(provider, model.model)))}
            fallback={(
              <p class="m-0 rounded-lg border border-dashed border-slate-300 p-3 text-[12px] text-slate-400 dark:border-slate-700 dark:text-slate-500">
                {t("model.empty", "暂无可用的模型。")}
              </p>
            )}
          >
            <For each={providers()}>
              {(provider) => {
                const options = () => provider.models.filter((model) =>
                  matches(provider, model.model));
                return (
                  <Show when={options().length}>
                    <div class="grid gap-0.5">
                      <p class="m-0 px-2 py-1 text-[10px] font-medium uppercase tracking-[0.08em] text-slate-400 dark:text-slate-500">
                        {provider.alias || provider.provider}
                      </p>
                      <For each={options()}>
                        {(model) => (
                          <div class="flex h-10 items-center justify-between gap-3 rounded-md px-2 hover:bg-slate-50 dark:hover:bg-slate-800/60">
                            <span class="min-w-0 truncate text-[13px] text-slate-600 dark:text-slate-300">
                              {model.model}
                            </span>
                            <Switch
                              checked={isEnabled(provider, model.model)}
                              onChange={() => toggle(provider, model.model)}
                              class="inline-flex shrink-0 items-center"
                            >
                              <Switch.Control
                                as="button"
                                type="button"
                                aria-label={isEnabled(provider, model.model)
                                  ? t("model.disable", "停用模型")
                                  : t("model.enable", "启用模型")}
                                class="relative h-5 w-9 rounded-full bg-slate-300 outline-none transition focus-visible:ring-2 focus-visible:ring-indigo-500/40 data-[checked]:bg-indigo-500 dark:bg-slate-700 dark:data-[checked]:bg-indigo-500"
                              >
                                <Switch.Thumb class="block h-4 w-4 translate-x-0.5 rounded-full bg-white shadow transition-transform data-[checked]:translate-x-4" />
                              </Switch.Control>
                            </Switch>
                          </div>
                        )}
                      </For>
                    </div>
                  </Show>
                );
              }}
            </For>
          </Show>
        </Show>
      </div>

      <Show when={error()}>
        <p role="alert" class="mt-3 text-[12px] font-medium text-red-600 dark:text-red-400">
          {error()}
        </p>
      </Show>

      <div class="mt-3 flex shrink-0 justify-end gap-2">
        <button
          type="button"
          onClick={props.onBack}
          disabled={saving()}
          class="h-9 rounded-lg border border-slate-300 px-3 text-[13px] font-medium text-slate-700 outline-none transition hover:bg-slate-100 disabled:opacity-60 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          {t("model.cancel", "取消")}
        </button>
        <button
          type="button"
          onClick={() => void save()}
          disabled={saving() || loading()}
          class="h-9 rounded-lg bg-indigo-500 px-4 text-[13px] font-medium text-white outline-none transition hover:bg-indigo-600 focus-visible:ring-2 focus-visible:ring-indigo-500/40 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {saving() ? t("model.saving", "保存中…") : t("model.save", "保存")}
        </button>
      </div>
    </div>
  );
}
