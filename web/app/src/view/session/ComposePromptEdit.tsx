import {createSignal, onSettled, Show} from "solid-js";
import {useNavigate} from "@solidjs/router";
import {
  ChatPromptInput,
  MessageTips,
  type ChatAttachment,
  type ChatPermission,
  type ProviderProps,
} from "@loong/ui";
import type {WorkspaceResponse} from "@loong/web-api";

import {useLocaleContext} from "../../context/LocaleContext";
import {useLoginContext} from "../../context/LoginContext";
import {useSessionContext} from "../../context/SessionContext";
import {useServerContext} from "../../context/ServerContext";
import {ModelSelector} from "./ModelSelector";
import {MoreMenu} from "./MoreMenu";
import {WorkspaceSelector} from "./WorkspaceSelector";

export interface ComposePromptEditProps {
  conversationId?: string;
}

/** 会话输入区：加载已启用模型并挂载模型 / thinking 选择。 */
export function ComposePromptEdit(props: ComposePromptEditProps) {
  const {serverApiClient, serverUrl} = useServerContext();
  const {loginUser} = useLoginContext();
  const {sessionChatExecutor} = useSessionContext();
  const {t} = useLocaleContext();
  const navigate = useNavigate();
  const [providers, setProviders] = createSignal<ProviderProps[]>([]);
  const [provider, setProvider] = createSignal("");
  const [model, setModel] = createSignal("");
  const [thinkingLevel, setThinkingLevel] = createSignal("");
  const [attachments, setAttachments] = createSignal<ChatAttachment[]>([]);
  const [workspace, setWorkspace] = createSignal<WorkspaceResponse | null>(null);
  const [permission, setPermission] = createSignal<ChatPermission>("read");
  const [sendError, setSendError] = createSignal<string | null>(null);
  const [sessionId] = createSignal(props.conversationId ?? crypto.randomUUID());
  let sessionCreated = Boolean(props.conversationId);

  const showSendError = (message: string) => {
    setSendError(null);
    setSendError(message);
  };

  const sendPrompt = async (content: string) => {
    const currentWorkspace = workspace();
    const user = loginUser();
    if (!currentWorkspace) {
      showSendError(t("chat.workspaceRequired", "请选择工作区"));
      return;
    }
    if (!permission()) {
      showSendError(t("chat.permissionRequired", "请选择操作权限"));
      return;
    }
    if (!provider() || !model()) {
      showSendError(t("chat.modelRequired", "请选择模型"));
      return;
    }
    if (!user) return;

    const title = content.slice(0, 10) || "New chat";
    if (!sessionCreated) {
      try {
        await serverApiClient().session.create({
          session_id: sessionId(),
          session_title: title,
          workspace_id: currentWorkspace.id,
        });
        sessionCreated = true;
      } catch (reason) {
        showSendError(reason instanceof Error ? reason.message : String(reason));
        return;
      }
    }

    sessionChatExecutor.start()
    sessionChatExecutor.enqueue({
      sessionId: sessionId(),
      workspaceId: currentWorkspace.id,
      sessionTitle: title,
      provider: provider(),
      model: model(),
      content,
    });
    if (props.conversationId !== sessionId()) {
      navigate(`/chat/${sessionId()}`, {replace: !props.conversationId});
    }
  };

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

      if (!props.conversationId) {
        setProvider("");
        setModel("");
        setThinkingLevel("");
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
    <div class="grid gap-1">
      <Show when={sendError()}>
        {(message) => (
          <MessageTips
            type="error"
            message={message()}
            duration={3000}
            onClose={() => setSendError(null)}
          />
        )}
      </Show>
      <ChatPromptInput
      providers={providers()}
      provider={provider()}
      model={model()}
      thinking_level={thinkingLevel()}
      attachments={attachments()}
      onRemoveAttachment={(id) => setAttachments((current) =>
        current.filter((attachment) => attachment.id !== id))}
      onSend={(content) => void sendPrompt(content)}
      permission={permission()}
      onPermissionChange={setPermission}
      more_view={<MoreMenu onFiles={addFiles} />}
      workspace_view={<WorkspaceSelector onSelect={setWorkspace} />}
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
    </div>
  );
}
