import {Accessor, createEffect, createSignal, onSettled, Show} from "solid-js";
import {useNavigate} from "@solidjs/router";
import {
  type ChatAttachment,
  type ChatPermission,
  ChatPromptInput,
  MessageTips,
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
import {saveSessionConfig} from "../../store/session-config";
import {emitRefreshWorkspaceSessions} from "../../event-bus";
import {toErrorMessage} from "../../runtime/http/http-client";
import {useChatContext} from "../../context/ChatContext";
import {newId} from "../../runtime/session/sse-message-util";

export interface ComposePromptEditProps {
  conversationId?: string;
  selectedWorkspace?: WorkspaceResponse | null;
  selectedPermission?: ChatPermission;
  selectedProvider?: string;
  selectedModel?: string;
  selectedThinkingLevel?: string;
  waitingSse?: Accessor<boolean>;
  /** 会话配置保存后通知宿主同步最新的 provider/model。 */
  onConfigSaved?: () => void;
}

/** 会话输入区：加载已启用模型并挂载模型 / thinking 选择。 */
export function ComposePromptEdit(props: ComposePromptEditProps) {
  const {serverApiClient} = useServerContext();
  const {loginUser} = useLoginContext();
  const {refreshWorkSpaceFunc} = useSessionContext();
  const {sessionChatExecutor} = useChatContext();
  const {t} = useLocaleContext();
  const navigate = useNavigate();

  const [sessionId] = createSignal(props.conversationId ?? crypto.randomUUID());

  const [selectedProvider, setSelectedProvider] = createSignal(props.selectedProvider ?? "");
  const [selectedModel, setSelectedModel] = createSignal(props.selectedModel ?? "");
  const [selectedThinkingLevel, setSelectedThinkingLevel] = createSignal(props.selectedThinkingLevel ?? "");
  const [selectedWorkspace, setSelectedWorkspace] = createSignal<WorkspaceResponse | null>(
    props.selectedWorkspace ?? null,
  );
  const [selectedPermission, setSelectedPermission] = createSignal<ChatPermission>(props.selectedPermission ?? "read");

  const [attachments, setAttachments] = createSignal<ChatAttachment[]>([]);

  const [sendError, setSendError] = createSignal<string | null>(null);

  const [workspaces, setWorkspaces] = createSignal<WorkspaceResponse[]>([]);
  const [providers, setProviders] = createSignal<ProviderProps[]>([]);

  let sessionCreated = Boolean(props.conversationId == "" || props.conversationId == null);

  const showSendError = (message: string) => {
    setSendError(null);
    setSendError(message);
  };

  const sendPrompt = async (content: string): Promise<boolean> => {
    const user = loginUser();
    if (!user) {
      showSendError(t("login.expired", "登录过期，请重新登录。"));
      return false;
    }
    const currentWorkspace = selectedWorkspace();
    if (!currentWorkspace) {
      showSendError(t("chat.workspaceRequired", "请选择工作区"));
      return false;
    }
    if (!selectedPermission()) {
      showSendError(t("chat.permissionRequired", "请选择操作权限"));
      return false;
    }
    if (!selectedProvider() || !selectedModel()) {
      showSendError(t("chat.modelRequired", "请选择模型"));
      return false;
    }

    const title = content.slice(0, 10) || "New chat";
    if (sessionCreated) {
      try {

        await serverApiClient.sessionConfig.save({
          sessionId: sessionId(),
          body: {
            workspace_id: currentWorkspace.id,
            workspace_mode: selectedPermission() === "full"
              ? "full"
              : selectedPermission() === "edit" ? "workspace_write" : "read_only",
            workspaces: currentWorkspace.path,
          },
        });

        await serverApiClient.session.create({
          body: {
            session_id: sessionId(),
            session_title: title,
            workspace_id: currentWorkspace.id,
          }
        });
        sessionCreated = false;
      } catch (reason) {
        showSendError(reason instanceof Error ? reason.message : String(reason));
        return false;
      }
    } else {

      try {
        await serverApiClient.sessionConfig.save({
          sessionId: sessionId(),
          body: {
            workspace_id: currentWorkspace.id,
            workspace_mode: selectedPermission() === "full"
              ? "full"
              : selectedPermission() === "edit" ? "workspace_write" : "read_only",
            workspaces: currentWorkspace.path,
          },
        });
      } catch (error) {
        showSendError(toErrorMessage(error));
        return false;
      }

    }

    saveSessionConfig(sessionId(), {
      workspace_id: currentWorkspace.id,
      permission: selectedPermission(),
      provider: selectedProvider(),
      model: selectedModel(),
      thinking_level: selectedThinkingLevel(),
    })
    props.onConfigSaved?.();

    if (props.conversationId !== sessionId()) {

      const result = await sessionChatExecutor.new_chat({
        session_id: sessionId(),
        workspace_id: currentWorkspace.id,
        session_title: title,
        provider: selectedProvider(),
        model: selectedModel(),
        thinking_level: selectedThinkingLevel(),
        content,
      });

      if (result) {
        showSendError(t("chat.send", "发送消息失败，请重试。"));
        return false;
      }

      void refreshWorkSpaceFunc(currentWorkspace.id)
      emitRefreshWorkspaceSessions(currentWorkspace.id);
      navigate(`/chat/${sessionId()}`, {replace: !props.conversationId});
    } else {
      
      sessionChatExecutor.enqueue({
        session_id: sessionId(),
        workspace_id: currentWorkspace.id,
        session_title: title,
        provider: selectedProvider(),
        model: selectedModel(),
        thinking_level: selectedThinkingLevel(),
        content,
      });
    }

    return true;
  };

  const addFiles = (files: File[]) => {
    setAttachments((current) => [
      ...current,
      ...files.map((file) => ({
        id: newId("file"),
        name: file.name,
      })),
    ]);
  };

  const loadModels = async () => {
    try {
      const result = await serverApiClient.supplierConfig.listModels();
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
    } catch {
      setProviders([]);
    }
  };

  const loadWorkSpaces = async () => {
    const result = await serverApiClient.workspace.list({page: 1, page_size: 100});
    const rows = result.rows ?? [];
    setWorkspaces(rows);
  }

  const stopSee = async () => {
    try {
      const result = await serverApiClient.events.stop({sessionId: sessionId()});
    } catch (e) {
      setSendError(toErrorMessage(e))
    }
  }

  onSettled(() => {
    void loadWorkSpaces();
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
        provider={selectedProvider()}
        model={selectedModel()}
        thinking_level={selectedThinkingLevel()}
        attachments={attachments()}
        onRemoveAttachment={(id) => setAttachments((current) =>
          current.filter((attachment) => attachment.id !== id))}
        onSend={sendPrompt}
        onStop={stopSee}
        busy={props.waitingSse ? props.waitingSse() : false}
        permission={selectedPermission()}
        onPermissionChange={setSelectedPermission}
        more_view={<MoreMenu onFiles={addFiles}/>}
        workspace_view={<WorkspaceSelector
          workspaces={workspaces()}
          value={selectedWorkspace()?.id}
          onSelect={(workspace) => setSelectedWorkspace(workspace)}
        />}
        model_view={(
          <ModelSelector
            providers={providers()}
            provider={selectedProvider()}
            model={selectedModel()}
            thinkingLevel={selectedThinkingLevel()}
            onModelSelect={(providerId, modelId, levels) => {
              setSelectedProvider(providerId);
              setSelectedModel(modelId);
              setSelectedThinkingLevel(levels[0] ?? "");
            }}
            onThinkingSelect={setSelectedThinkingLevel}
            onProvidersRefresh={() => void loadModels()}
          />
        )}
      />
    </div>
  );
}
