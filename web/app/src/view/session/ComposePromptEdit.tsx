import {createSignal, onSettled} from "solid-js";
import {ChatPromptInput, type ProviderProps} from "@loong/ui";

import {useServerContext} from "../../context/ServerContext";
import {ModelSelector} from "./ModelSelector";

export interface ComposePromptEditProps {
  conversationId?: string;
}

/** 会话输入区：加载已启用模型并挂载模型 / thinking 选择。 */
export function ComposePromptEdit(props: ComposePromptEditProps) {
  const {serverApiClient} = useServerContext();
  const [providers, setProviders] = createSignal<ProviderProps[]>([]);
  const [provider, setProvider] = createSignal("");
  const [model, setModel] = createSignal("");
  const [thinkingLevel, setThinkingLevel] = createSignal("");

  onSettled(() => {
    void serverApiClient().supplierConfig.listModels().then((result) => {
      const mapped: ProviderProps[] = result
        .map((item) => ({
          provider: item.provider,
          provider_name: item.alias || item.provider,
          provider_alias: item.alias || item.provider,
          models: item.models
            .filter((option) => option.enabled)
            .map((option) => ({
              model: option.model,
              thinking: option.reasoning_effort.length > 0,
              thinking_levels: option.reasoning_effort,
            })),
        }))
        .filter((item) => item.models.length > 0);

      setProviders(mapped);
      const firstProvider = mapped[0];
      const firstModel = firstProvider?.models[0];
      setProvider(firstProvider?.provider ?? "");
      setModel(firstModel?.model ?? "");
      setThinkingLevel(firstModel?.thinking_levels[0] ?? "");
    }).catch(() => {
      setProviders([]);
    });
  });



  return (
    <ChatPromptInput
      providers={providers()}
      provider={provider()}
      model={model()}
      thinking_level={thinkingLevel()}
      model_view={(
        <ModelSelector
          providers={providers()}
          provider={provider()}
          model={model()}
          thinkingLevel={thinkingLevel()}
          onModelSelect={(providerId, modelId, levels) => {
            setProvider(providerId);
            setModel(modelId);
            setThinkingLevel(levels[0] ?? "");
          }}
          onThinkingSelect={setThinkingLevel}
        />
      )}
    />
  );
}
