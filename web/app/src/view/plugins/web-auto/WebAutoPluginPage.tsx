import {For, Show, createEffect, createMemo, createSignal, onCleanup, onSettled} from "solid-js";
import type {WorkspaceResponse} from "@loong/web-api";
import {useLocaleContext} from "../../../context/LocaleContext";
import {useServerContext} from "../../../context/ServerContext";
import {FlowCanvas} from "./FlowCanvas";
import {FlowForm} from "./FlowForm";
import {FlowList} from "./FlowList";
import {NodeEditor} from "./NodeEditor";
import {
  DEFAULT_DOM_SCOPE,
  DEFAULT_POLICY,
  WEB_AUTO_ACTIONS,
  actionDefinition,
  defaultCanvas,
  defaultFlow,
  defaultProject,
  nextEdgeId,
  nextNodeId,
  type WebAutoActionDefinition,
} from "./actions";
import {
  createWebAutoProject,
  normalizeWebAutoProject,
  publishWebAutoVersion,
  saveWebAutoDraft,
  selectWebAutoVersion,
} from "./storage";
import type {
  FieldType,
  WebAutoFlow,
  WebAutoNode,
  WebAutoProject,
  WebAutoValidationResult,
  WebAutoCanvas,
} from "./types";
import {computeFlowHash, validateFlow} from "./validation";

const pageButton = "inline-flex h-7 items-center rounded-md border border-slate-200 px-2 text-[11px] text-slate-600 outline-none transition hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-indigo-500/30 disabled:cursor-default disabled:opacity-40 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800";
const primaryButton = "inline-flex h-7 items-center rounded-md bg-indigo-500 px-2.5 text-[11px] font-medium text-white outline-none transition hover:bg-indigo-600 focus-visible:ring-2 focus-visible:ring-indigo-500/40 disabled:cursor-default disabled:opacity-40";
const tabButton = "shrink-0 rounded-md px-2 py-1 text-[11px] outline-none transition focus-visible:ring-2 focus-visible:ring-indigo-500/30";

export interface WebAutoPluginPageProps {
  workspace: WorkspaceResponse;
}

export function WebAutoPluginPage(props: WebAutoPluginPageProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
  const initial = defaultProject();
  const [project, setProject] = createSignal<WebAutoProject>(initial);
  const [flowList, setFlowList] = createSignal<WebAutoProject[]>([]);
  const [view, setView] = createSignal<"list" | "form" | "editor">("list");
  const [formMode, setFormMode] = createSignal<"create" | "edit">("create");
  const [formFlowId, setFormFlowId] = createSignal<string | null>(null);
  const [formName, setFormName] = createSignal("");
  const [selectedNodeId, setSelectedNodeId] = createSignal<string | null>(initial.draft.flow.nodes[0]?.id ?? null);
  const [tab, setTab] = createSignal<"draft" | "versions" | "runs">("draft");
  const [validation, setValidation] = createSignal<WebAutoValidationResult | null>(initial.draft.meta.last_validation ?? null);
  const [message, setMessage] = createSignal("");
  const [error, setError] = createSignal("");
  const [versionInput, setVersionInput] = createSignal(initial.manifest.version);
  const [busy, setBusy] = createSignal(false);
  const [draftRevision, setDraftRevision] = createSignal(0);
  const [pendingEdgeFrom, setPendingEdgeFrom] = createSignal<string | null>(null);
  const [fullscreen, setFullscreen] = createSignal(false);
  let pageRoot: HTMLDivElement | undefined;
  let saveTimer: ReturnType<typeof setTimeout> | undefined;

  const flow = () => project().draft.flow;
  const selectedNode = createMemo(() => flow().nodes.find((node) => node.id === selectedNodeId()));
  const currentVersion = () => project().current?.version ?? null;
  const issues = () => validation()?.issues ?? [];
  const versionEntries = () => Object.entries(project().versions).sort(([left], [right]) => right.localeCompare(left, undefined, {numeric: true}));

  const markChanged = () => setDraftRevision((value) => value + 1);

  const handleFullscreenChange = () => {
    setFullscreen(document.fullscreenElement === pageRoot);
  };

  const toggleFullscreen = async () => {
    try {
      if (document.fullscreenElement === pageRoot) {
        await document.exitFullscreen();
      } else if (pageRoot) {
        await pageRoot.requestFullscreen();
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    }
  };

  onSettled(() => {
    handleFullscreenChange();
    document.addEventListener("fullscreenchange", handleFullscreenChange);
  });
  onCleanup(() => {
    document.removeEventListener("fullscreenchange", handleFullscreenChange);
    if (pageRoot && document.fullscreenElement === pageRoot) {
      void document.exitFullscreen().catch(() => undefined);
    }
  });

  const workspacePath = () => props.workspace.path[0] || undefined;

  const saveProjectToWorkspace = async (current: WebAutoProject) => {
    await serverApiClient.plugins.save({
      body: {
        plugin_id: current.manifest.id,
        workspace_path: workspacePath(),
        data: current as unknown as Record<string, unknown>,
      },
    });
  };

  const syncProjectToWorkspace = async (current: WebAutoProject) => {
    try {
      await saveProjectToWorkspace(current);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    }
  };

  const applyProjectToList = (next: WebAutoProject) => {
    setFlowList((current) => current.some((item) => item.manifest.id === next.manifest.id)
      ? current.map((item) => item.manifest.id === next.manifest.id ? next : item)
      : [next, ...current]);
  };

  const refreshFlows = async (): Promise<WebAutoProject[]> => {
    try {
      const response = await serverApiClient.plugins.list({workspace_path: workspacePath()});
      const flows = (response.plugins ?? []).map((item) => normalizeWebAutoProject(item as Partial<WebAutoProject>));
      setFlowList(flows);
      return flows;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      return [];
    }
  };

  const persistDraft = async (): Promise<boolean> => {
    const current = project();
    const result = saveWebAutoDraft(current, current.draft.flow, current.draft.canvas, current.draft.meta.draft_rev);
    if (result.conflict) {
      setError(t("webAuto.conflict", "草稿冲突，请刷新后再保存"));
      return false;
    }
    if (result.saved) {
      setProject(result.project);
      applyProjectToList(result.project);
      try {
        await saveProjectToWorkspace(result.project);
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : String(reason));
        return false;
      }
      setError("");
      setMessage(t("webAuto.saved", "草稿已保存"));
    }
    return true;
  };

  const enterEditor = (next: WebAutoProject) => {
    setProject(next);
    setSelectedNodeId(next.draft.flow.nodes[0]?.id ?? null);
    setValidation(next.draft.meta.last_validation ?? null);
    setVersionInput(next.manifest.version);
    setTab("draft");
    setPendingEdgeFrom(null);
    setMessage("");
    setError("");
    setView("editor");
  };

  const openFlow = async (id: string) => {
    setBusy(true);
    try {
      const data = await serverApiClient.plugins.load({plugin_id: id, workspace_path: workspacePath()});
      enterEditor(normalizeWebAutoProject(data as Partial<WebAutoProject>));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };

  const createFlow = () => {
    setFormMode("create");
    setFormFlowId(null);
    setFormName("");
    setView("form");
  };

  const saveFlowForm = async (name: string) => {
    const trimmed = name.trim();
    if (!trimmed) {
      setError(t("webAuto.renameEmpty", "流程名称不能为空"));
      return;
    }
    try {
      if (formMode() === "create") {
        const next = createWebAutoProject(trimmed);
        await saveProjectToWorkspace(next);
        applyProjectToList(next);
        enterEditor(next);
        return;
      }
      const id = formFlowId();
      if (!id) return;
      const data = await serverApiClient.plugins.load({plugin_id: id, workspace_path: workspacePath()});
      const next = normalizeWebAutoProject(data as Partial<WebAutoProject>);
      next.manifest = {...next.manifest, name: trimmed};
      next.draft = {
        ...next.draft,
        flow: {...next.draft.flow, alias: trimmed},
        meta: {...next.draft.meta, updated_at: new Date().toISOString()},
      };
      await saveProjectToWorkspace(next);
      applyProjectToList(next);
      if (project().manifest.id === id) {
        setProject(next);
        setVersionInput(next.manifest.version);
      }
      setError("");
      setMessage(t("webAuto.renamed", "流程已重命名"));
      setView("list");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    }
  };

  const deleteFlow = async (id: string) => {
    if (!window.confirm(t("webAuto.deleteConfirm", "删除该流程及其版本和运行记录？"))) return;
    try {
      await serverApiClient.plugins.remove({
        plugin_id: id,
        query: {workspace_path: workspacePath()},
      });
      await refreshFlows();
      setError("");
      setMessage(t("webAuto.flowDeleted", "流程已删除"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    }
  };

  void refreshFlows();

  createEffect(
    () => draftRevision(),
    (revision) => {
      if (revision === 0) return;
      clearTimeout(saveTimer);
      saveTimer = setTimeout(() => {
        void persistDraft();
      }, 600);
    },
  );
  onCleanup(() => clearTimeout(saveTimer));

  const updateFlow = (updater: (current: WebAutoFlow) => WebAutoFlow) => {
    setProject((current) => ({
      ...current,
      draft: {...current.draft, flow: updater(current.draft.flow)},
    }));
    markChanged();
  };

  const updateFlowName = (name: string) => {
    const trimmed = name.trim();
    setProject((current) => ({
      ...current,
      manifest: {...current.manifest, name: trimmed || current.manifest.name},
      draft: {
        ...current.draft,
        flow: {...current.draft.flow, alias: name.trim() || undefined},
      },
    }));
    markChanged();
  };

  const updateCanvas = (updater: (current: WebAutoCanvas) => WebAutoCanvas) => {
    setProject((current) => ({
      ...current,
      draft: {...current.draft, canvas: updater(current.draft.canvas)},
    }));
    markChanged();
  };

  const updateNode = (id: string, patch: Partial<WebAutoNode>) => {
    updateFlow((current) => ({
      ...current,
      nodes: current.nodes.map((node) => node.id === id ? {...node, ...patch} : node),
    }));
  };

  const addNode = (action: WebAutoActionDefinition) => {
    const id = nextNodeId(flow(), action.id);
    const node: WebAutoNode = {
      id,
      name: action.label,
      kind: "action",
      action_id: action.id,
      params: {...action.defaultParams},
      target: action.requiresTarget
        ? {selector_priority: ["testid", "role", "label", "css"], field_type: action.fieldType as FieldType | undefined}
        : undefined,
      dom_scope: action.usesDomScope ? {...DEFAULT_DOM_SCOPE} : undefined,
      policy: {...DEFAULT_POLICY},
      enabled: true,
    };
    updateFlow((current) => ({...current, nodes: [...current.nodes, node]}));
    updateCanvas((current) => ({
      ...current,
      positions: {
        ...current.positions,
        [id]: {x: 32 + (flow().nodes.length % 3) * 270, y: 32 + Math.floor(flow().nodes.length / 3) * 116},
      },
    }));
    setSelectedNodeId(id);
  };

  const removeNode = (id: string) => {
    updateFlow((current) => ({
      ...current,
      nodes: current.nodes.filter((node) => node.id !== id),
      edges: current.edges.filter((edge) => edge.from !== id && edge.to !== id),
    }));
    if (selectedNodeId() === id) setSelectedNodeId(flow().nodes.find((node) => node.id !== id)?.id ?? null);
    updateCanvas((current) => {
      const positions = {...current.positions};
      delete positions[id];
      return {...current, positions};
    });
  };

  const addEdge = () => {
    const nodes = flow().nodes;
    if (nodes.length < 2) {
      setError("至少需要两个节点才能添加连线");
      return;
    }
    const from = selectedNodeId() && nodes.some((node) => node.id === selectedNodeId())
      ? selectedNodeId()!
      : nodes[0].id;
    const to = nodes.find((node) => node.id !== from)?.id;
    if (!to) return;
    updateFlow((current) => ({
      ...current,
      edges: [...current.edges, {id: nextEdgeId(current), from, to, kind: "next"}],
    }));
  };

  const addEdgeBetween = (from: string, to: string) => {
    if (from === to) return;
    updateFlow((current) => ({
      ...current,
      edges: [...current.edges, {id: nextEdgeId(current), from, to, kind: "next"}],
    }));
    setPendingEdgeFrom(null);
  };

  const updateEdge = (id: string, patch: Partial<WebAutoFlow["edges"][number]>) => {
    updateFlow((current) => ({
      ...current,
      edges: current.edges.map((edge) => edge.id === id ? {...edge, ...patch} : edge),
    }));
  };

  const removeEdge = (id: string) => {
    updateFlow((current) => ({...current, edges: current.edges.filter((edge) => edge.id !== id)}));
  };

  const moveNode = (id: string, x: number, y: number) => {
    updateCanvas((current) => ({
      ...current,
      positions: {...current.positions, [id]: {x, y}},
    }));
  };

  const runValidation = () => {
    const result = validateFlow(flow(), {...project().manifest, version: versionInput().trim()});
    setValidation(result);
    const next = {
      ...project(),
      draft: {...project().draft, meta: {...project().draft.meta, last_validation: result}},
    };
    setProject(next);
    applyProjectToList(next);
    void syncProjectToWorkspace(next);
    setError("");
    setMessage(result.valid ? t("webAuto.valid", "校验通过") : t("webAuto.invalid", "校验未通过"));
    return result.valid;
  };

  const publish = async () => {
    if (!(await persistDraft())) return;
    const version = versionInput().trim();
    const manifest = {...project().manifest, version};
    if (project().versions[version]) {
      setError(`版本已存在且不可覆盖: ${version}`);
      return;
    }
    const result = validateFlow(flow(), manifest);
    setValidation(result);
    if (!result.valid) {
      setError(t("webAuto.invalid", "校验未通过"));
      return;
    }
    setBusy(true);
    setError("");
    try {
      const hash = await computeFlowHash(manifest, flow());
      const next = publishWebAutoVersion(project(), flow(), manifest, version, hash);
      setProject(next);
      applyProjectToList(next);
      await saveProjectToWorkspace(next);
      setMessage(t("webAuto.published", "版本已发布"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };

  const activateVersion = async (version: string) => {
    if (!(await persistDraft())) return;
    const next = selectWebAutoVersion(project(), version);
    if (!next) {
      setError(`版本不存在: ${version}`);
      return;
    }
    setProject(next);
    applyProjectToList(next);
    await saveProjectToWorkspace(next);
    setVersionInput(version);
    setError("");
    setMessage(`${t("webAuto.current", "当前")}: ${version}`);
  };

  return (
    <div
      ref={pageRoot}
      class={`flex min-h-0 flex-1 flex-col ${
        fullscreen() ? "h-screen w-screen bg-white dark:bg-slate-950" : ""
      }`}
    >
      <Show
        when={view() === "editor"}
      fallback={
        <Show
          when={view() === "form"}
          fallback={
            <FlowList
              workspace={props.workspace}
              flows={flowList()}
              onCreate={createFlow}
              onOpen={openFlow}
              onDelete={(id) => void deleteFlow(id)}
              fullscreen={fullscreen()}
              onToggleFullscreen={() => void toggleFullscreen()}
            />
          }
        >
          <FlowForm
            mode={formMode()}
            initialName={formName()}
            workspace={props.workspace}
            onSave={(name) => void saveFlowForm(name)}
            onCancel={() => setView("list")}
          />
        </Show>
      }
    >
      <div class="flex min-h-0 flex-1 flex-col">
      <header class="flex shrink-0 flex-wrap items-center gap-2 border-b border-slate-200 px-3 py-2 dark:border-slate-800">
        <button
          type="button"
          onClick={() => {
            void persistDraft();
            void refreshFlows();
            setView("list");
          }}
          class={pageButton}
        >
          ← {t("webAuto.flowList", "流程列表")}
        </button>
        <button
          type="button"
          onClick={() => void toggleFullscreen()}
          aria-label={fullscreen() ? t("webAuto.exitFullscreen", "退出全屏") : t("webAuto.fullscreen", "全屏")}
          title={fullscreen() ? t("webAuto.exitFullscreen", "退出全屏") : t("webAuto.fullscreen", "全屏")}
          class="grid h-7 w-7 place-items-center rounded-md border border-slate-200 text-[13px] text-slate-500 outline-none transition hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-indigo-500/30 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
        >
          {fullscreen() ? "⤢" : "⛶"}
        </button>
        <div class="min-w-0 flex-1">
          <div class="truncate text-[13px] font-semibold text-slate-700 dark:text-slate-200">
            {flow().alias?.trim() || project().manifest.name}
          </div>
          <div class="truncate text-[10px] text-slate-400 dark:text-slate-500">
            {project().manifest.id} · {t("webAuto.saveDraftHint", "草稿会自动保存")}
          </div>
          <div class="truncate text-[10px] text-slate-400 dark:text-slate-500">
            {t("webAuto.workspace", "工作目录")}: {props.workspace.name?.trim() || props.workspace.path[0] || props.workspace.id}
          </div>
        </div>
        <label class="flex items-center gap-1 text-[11px] text-slate-500 dark:text-slate-400">
          {t("webAuto.version", "版本")}
          <input aria-label={t("webAuto.version", "版本")} value={versionInput()} onInput={(event) => setVersionInput(event.currentTarget.value)} class="h-7 w-20 rounded-md border border-slate-200 bg-white px-1.5 text-[11px] text-slate-700 outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-200"/>
        </label>
        <button type="button" onClick={() => void persistDraft()} class={pageButton}>{t("webAuto.save", "保存草稿")}</button>
        <button type="button" onClick={runValidation} class={pageButton}>{t("webAuto.validate", "校验")}</button>
        <button type="button" onClick={() => void publish()} disabled={busy()} class={primaryButton}>{t("webAuto.publish", "发布")}</button>
      </header>

      <div role="tablist" aria-label={t("webAuto.title", "Web 自动化流程")} class="no-scrollbar flex shrink-0 items-center gap-1 overflow-x-auto border-b border-slate-200 px-3 py-1.5 dark:border-slate-800">
        <button type="button" role="tab" aria-selected={tab() === "draft" ? "true" : "false"} onClick={() => setTab("draft")} class={`${tabButton} ${tab() === "draft" ? "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300" : "text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"}`}>
          {t("webAuto.tab.draft", "流程")}
        </button>
        <button type="button" role="tab" aria-selected={tab() === "versions" ? "true" : "false"} onClick={() => setTab("versions")} class={`${tabButton} ${tab() === "versions" ? "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300" : "text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"}`}>
          {t("webAuto.tab.versions", "版本")}
        </button>
        <button type="button" role="tab" aria-selected={tab() === "runs" ? "true" : "false"} onClick={() => setTab("runs")} class={`${tabButton} ${tab() === "runs" ? "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300" : "text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"}`}>
          {t("webAuto.tab.runs", "运行记录")}
        </button>
        <span class="ml-auto shrink-0 text-[10px] text-slate-400">
          {validation()?.valid ? "✓" : validation() ? "!" : "·"} rev {project().draft.meta.draft_rev}
        </span>
      </div>

      <Show when={error()}>
        <p role="alert" class="m-0 shrink-0 border-b border-red-200 bg-red-50 px-3 py-1.5 text-[11px] text-red-600 dark:border-red-500/20 dark:bg-red-500/10 dark:text-red-300">{error()}</p>
      </Show>
      <Show when={message()}>
        <p class="m-0 shrink-0 border-b border-slate-200 px-3 py-1.5 text-[11px] text-slate-500 dark:border-slate-800 dark:text-slate-400">{message()}</p>
      </Show>
      <Show when={issues().length > 0}>
        <div class="max-h-32 shrink-0 overflow-y-auto border-b border-amber-200 bg-amber-50/70 px-3 py-1.5 dark:border-amber-500/20 dark:bg-amber-500/10">
          <For each={issues()}>{(item) => (
            <p class={`m-0 py-0.5 text-[10px] ${item.severity === "error" ? "text-red-600 dark:text-red-300" : "text-amber-700 dark:text-amber-300"}`}>
              {item.path}: {item.message}
            </p>
          )}</For>
        </div>
      </Show>

      <div class="min-h-0 flex-1 overflow-y-auto p-3">
        <Show when={tab() === "draft"}>
          <div class="grid gap-3">
            <label class="grid gap-1 text-[11px] text-slate-500 dark:text-slate-400">
              {t("webAuto.flowName", "流程名称")}
              <input
                aria-label={t("webAuto.flowName", "流程名称")}
                value={flow().alias ?? ""}
                onInput={(event) => updateFlowName(event.currentTarget.value)}
                class="h-8 w-full rounded-md border border-slate-200 bg-white px-2 text-[12px] text-slate-700 outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-200"
              />
            </label>
            <section class="grid gap-2">
              <div class="flex items-center justify-between gap-2">
                <h2 class="m-0 text-[12px] font-semibold text-slate-700 dark:text-slate-200">{t("webAuto.addAction", "添加动作")}</h2>
                <span class="text-[10px] text-slate-400">{project().current ? `${t("webAuto.current", "当前")}: ${project().current!.version}` : "draft"}</span>
              </div>
              <div class="grid grid-cols-2 gap-1.5">
                <For each={WEB_AUTO_ACTIONS}>{(action) => (
                  <button type="button" title={action.description} onClick={() => addNode(action)} class="min-w-0 rounded-lg border border-slate-200 px-2 py-1.5 text-left text-[11px] text-slate-600 outline-none transition hover:border-indigo-300 hover:bg-indigo-50/60 focus-visible:ring-2 focus-visible:ring-indigo-500/30 dark:border-slate-700 dark:text-slate-300 dark:hover:border-indigo-500/40 dark:hover:bg-indigo-500/10">
                    <span class="block truncate font-medium">{action.label}</span>
                    <span class="block truncate text-[10px] text-slate-400">{action.id}</span>
                  </button>
                )}</For>
              </div>
            </section>

            <section class="grid gap-2">
              <div class="flex items-center justify-between gap-2">
                <h2 class="m-0 text-[12px] font-semibold text-slate-700 dark:text-slate-200">{t("webAuto.canvas", "流程画布")}</h2>
                <button
                  type="button"
                  onClick={() => updateCanvas((current) => ({...current, viewport: {x: 0, y: 0, zoom: 1}}))}
                  class="rounded px-1.5 py-0.5 text-[10px] text-slate-400 outline-none transition hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/30 dark:hover:text-slate-200"
                >
                  {t("webAuto.resetCanvas", "重置视图")}
                </button>
              </div>
              <FlowCanvas
                nodes={flow().nodes}
                edges={flow().edges}
                canvas={project().draft.canvas}
                selectedId={selectedNodeId()}
                pendingEdgeFrom={pendingEdgeFrom()}
                onSelect={(id) => {
                  setSelectedNodeId(id);
                  setPendingEdgeFrom(null);
                }}
                onMove={moveNode}
                onViewport={(viewport) => updateCanvas((current) => ({...current, viewport}))}
                onSetEdgeSource={setPendingEdgeFrom}
                onAddEdge={addEdgeBetween}
                onCanvasClick={() => setPendingEdgeFrom(null)}
              />
            </section>

            <section class="grid gap-2">
              <div class="flex items-center justify-between gap-2">
                <h2 class="m-0 text-[12px] font-semibold text-slate-700 dark:text-slate-200">{t("webAuto.nodes", "节点")} ({flow().nodes.length})</h2>
              </div>
              <div class="grid gap-1.5">
                <For each={flow().nodes}>{(node) => (
                  <div class={`flex min-w-0 items-center gap-1 rounded-lg border transition ${selectedNodeId() === node.id ? "border-indigo-300 bg-indigo-50/60 dark:border-indigo-500/40 dark:bg-indigo-500/10" : "border-slate-200 dark:border-slate-700"}`}>
                    <button type="button" onClick={() => setSelectedNodeId(node.id)} class="flex min-w-0 flex-1 items-center gap-2 px-2 py-1.5 text-left outline-none">
                      <span class={`h-1.5 w-1.5 shrink-0 rounded-full ${node.enabled !== false ? "bg-emerald-500" : "bg-slate-300"}`}/>
                      <span class="grid min-w-0">
                        <span class="truncate text-[11px] font-medium text-slate-700 dark:text-slate-200">{node.alias?.trim() || node.name}</span>
                        <span class="truncate text-[10px] text-slate-400">{node.alias?.trim() ? `${node.name} · ${node.id}` : `${node.id} · ${node.action_id ?? node.kind}`}</span>
                      </span>
                    </button>
                    <button type="button" aria-label={t("webAuto.delete", "删除")} title={t("webAuto.delete", "删除")} onClick={() => removeNode(node.id)} class="mr-1 grid h-6 w-6 shrink-0 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-red-50 hover:text-red-500 focus-visible:ring-2 focus-visible:ring-red-500/30 dark:hover:bg-red-500/10">
                      ×
                    </button>
                  </div>
                )}</For>
              </div>
            </section>

            <Show when={selectedNode()} fallback={<p class="m-0 rounded-lg border border-dashed border-slate-200 p-3 text-center text-[11px] text-slate-400 dark:border-slate-700">{t("webAuto.selectNode", "选择一个节点进行编辑")}</p>}>
              {(node) => (
                <section class="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
                  <NodeEditor node={node()} onChange={(patch) => updateNode(node().id, patch)} onRemove={() => removeNode(node().id)}/>
                </section>
              )}
            </Show>

            <section class="grid gap-2">
              <div class="flex items-center justify-between gap-2">
                <h2 class="m-0 text-[12px] font-semibold text-slate-700 dark:text-slate-200">{t("webAuto.edges", "连线")} ({flow().edges.length})</h2>
                <button type="button" onClick={addEdge} class={pageButton}>{t("webAuto.addEdge", "添加连线")}</button>
              </div>
              <For each={flow().edges}>{(edge) => (
                <div class="grid gap-1.5 rounded-lg border border-slate-200 p-2 dark:border-slate-700">
                  <div class="grid grid-cols-[1fr_1fr_auto] gap-1.5">
                    <select aria-label={`${t("webAuto.from", "起点")} ${edge.id}`} value={edge.from} onChange={(event) => updateEdge(edge.id, {from: event.currentTarget.value})} class="h-7 min-w-0 rounded-md border border-slate-200 bg-white px-1 text-[10px] text-slate-600 outline-none dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-300">
                      <For each={flow().nodes}>{(node) => <option value={node.id}>{node.id}</option>}</For>
                    </select>
                    <select aria-label={`${t("webAuto.to", "终点")} ${edge.id}`} value={edge.to} onChange={(event) => updateEdge(edge.id, {to: event.currentTarget.value})} class="h-7 min-w-0 rounded-md border border-slate-200 bg-white px-1 text-[10px] text-slate-600 outline-none dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-300">
                      <For each={flow().nodes}>{(node) => <option value={node.id}>{node.id}</option>}</For>
                    </select>
                    <button type="button" aria-label={t("webAuto.delete", "删除")} onClick={() => removeEdge(edge.id)} class="grid h-7 w-7 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-red-50 hover:text-red-500 dark:hover:bg-red-500/10">×</button>
                  </div>
                  <div class="grid grid-cols-[auto_1fr] items-center gap-1.5">
                    <select aria-label={`${t("webAuto.kind", "类型")} ${edge.id}`} value={edge.kind ?? "next"} onChange={(event) => updateEdge(edge.id, {kind: event.currentTarget.value as WebAutoFlow["edges"][number]["kind"]})} class="h-7 rounded-md border border-slate-200 bg-white px-1 text-[10px] text-slate-600 outline-none dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-300">
                      <option value="next">next</option>
                      <option value="pass">pass</option>
                      <option value="fail">fail</option>
                    </select>
                    <input aria-label={`${t("webAuto.when", "条件")} ${edge.id}`} placeholder={t("webAuto.when", "条件")} value={edge.when ?? ""} onInput={(event) => updateEdge(edge.id, {when: event.currentTarget.value || undefined})} class="h-7 min-w-0 rounded-md border border-slate-200 bg-white px-1.5 text-[10px] text-slate-600 outline-none focus:border-indigo-400 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-300"/>
                  </div>
                </div>
              )}</For>
            </section>

          </div>
        </Show>

        <Show when={tab() === "versions"}>
          <div class="grid gap-2">
            <Show when={versionEntries().length === 0}>
              <p class="m-0 rounded-lg border border-dashed border-slate-200 p-4 text-center text-[11px] text-slate-400 dark:border-slate-700">{t("webAuto.noVersions", "暂无已发布版本")}</p>
            </Show>
            <For each={versionEntries()}>{([version, snapshot]) => (
              <article class="grid gap-1.5 rounded-lg border border-slate-200 p-2 dark:border-slate-700">
                <div class="flex items-center gap-2">
                  <strong class="text-[12px] text-slate-700 dark:text-slate-200">v{version}</strong>
                  <Show when={currentVersion() === version}>
                    <span class="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300">{t("webAuto.current", "当前")}</span>
                  </Show>
                  <button type="button" onClick={() => activateVersion(version)} disabled={currentVersion() === version} class={`${pageButton} ml-auto h-6 px-1.5 text-[10px]`}>{t("webAuto.activate", "切换")}</button>
                </div>
                <div class="text-[10px] text-slate-400">{snapshot.manifest.name} · {snapshot.flow.nodes.length} nodes</div>
                <code class="break-all rounded bg-slate-50 px-1.5 py-1 text-[10px] text-slate-500 dark:bg-slate-800/60 dark:text-slate-400">{snapshot.checksum}</code>
              </article>
            )}</For>
          </div>
        </Show>

        <Show when={tab() === "runs"}>
          <div class="grid gap-2">
            <Show when={project().runs.length === 0}>
              <p class="m-0 rounded-lg border border-dashed border-slate-200 p-4 text-center text-[11px] text-slate-400 dark:border-slate-700">{t("webAuto.noRuns", "暂无运行记录")}</p>
            </Show>
            <For each={project().runs}>{(run) => (
              <article class="grid gap-1 rounded-lg border border-slate-200 p-2 dark:border-slate-700">
                <div class="flex items-center gap-2">
                  <span class={`rounded px-1.5 py-0.5 text-[10px] ${run.receipt.status === "dry_run" ? "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300" : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"}`}>{run.receipt.status}</span>
                  <span class="truncate text-[10px] text-slate-400">{run.receipt.run_id}</span>
                </div>
                <div class="text-[10px] text-slate-500 dark:text-slate-400">{run.receipt.started_at} · {run.steps.length} steps</div>
                <div class="text-[10px] text-slate-400">{run.steps.map((step) => `${step.node_id}:${step.status}`).join(" · ")}</div>
              </article>
            )}</For>
          </div>
        </Show>
      </div>
      </div>
      </Show>
    </div>
  );
}
