import {createSignal, onSettled} from "solid-js";
import {ChatPromptInput, type ChatAttachment, type ProviderProps} from "@loong/ui";

import {useServerContext} from "../../context/ServerContext";
import {ModelSelector} from "./ModelSelector";
import {MoreMenu} from "./MoreMenu";
import {WorkspaceSelector} from "./WorkspaceSelector";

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
  const [attachments, setAttachments] = createSignal<ChatAttachment[]>([]);

  const addFiles = (files: File[]) => {
    setAttachments((current) => [
      ...current,
      ...files.map((file) => ({
        id: crypto.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`,
        name: file.name,
      })),
    ]);
  };

  const loadModels = async () => {
    try {
      const result = await serverApiClient().supplierConfig.listModels();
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

      const currentModel = mapped
        .find((item) => item.provider === provider())
        ?.models.find((item) => item.model === model());
      if (currentModel) {
        if (!currentModel.thinking_levels.includes(thinkingLevel())) {
          setThinkingLevel(currentModel.thinking_levels[0] ?? "");
        }
        return;
      }

      const firstProvider = mapped[0];
      const firstModel = firstProvider?.models[0];
      setProvider(firstProvider?.provider ?? "");
      setModel(firstModel?.model ?? "");
      setThinkingLevel(firstModel?.thinking_levels[0] ?? "");
    } catch {
      setProviders([]);
    }
  };

  onSettled(() => {
    void loadModels();
  });

  return (
    <ChatPromptInput
      providers={providers()}
      provider={provider()}
      model={model()}
      thinking_level={thinkingLevel()}
      attachments={attachments()}
      onRemoveAttachment={(id) => setAttachments((current) =>
        current.filter((attachment) => attachment.id !== id))}
      more_view={<MoreMenu onFiles={addFiles} />}
      workspace_view={<WorkspaceSelector />}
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
          onProvidersRefresh={() => void loadModels()}
        />
      )}
    />
  );
}
