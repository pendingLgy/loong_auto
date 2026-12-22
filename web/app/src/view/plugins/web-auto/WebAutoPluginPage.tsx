import {For, Show, createEffect, createMemo, createSignal, onCleanup, onSettled} from "solid-js";
import type {WorkspaceResponse} from "@loong/web-api";
import {useLocaleContext} from "../../../context/LocaleContext";
import {useServerContext} from "../../../context/ServerContext";
import {FlowForm} from "./FlowForm";
import {FlowList} from "./FlowList";
import {NodeEditor} from "./NodeEditor";
import {defaultNode, defaultProject, nextNodeId} from "./actions";
import {
  createWebAutoProject,
  normalizeWebAutoProject,
  publishWebAutoVersion,
  saveWebAutoDraft,
  selectWebAutoVersion,
} from "./storage";
import type {
  WebAutoFlow,
  WebAutoNode,
  WebAutoProject,
  WebAutoValidationResult,
} from "./types";
import {computeFlowHash, validateFlow} from "./validation";

const pageButton = "inline-flex h-7 items-center rounded-md border border-slate-200 px-2 text-[11px] text-slate-600 outline-none transition hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-indigo-500/30 disabled:cursor-default disabled:opacity-40 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800";
const primaryButton = "inline-flex h-7 items-center rounded-md bg-indigo-500 px-2.5 text-[11px] font-medium text-white outline-none transition hover:bg-indigo-600 focus-visible:ring-2 focus-visible:ring-indigo-500/40 disabled:cursor-default disabled:opacity-40";
const tabButton = "shrink-0 rounded-md px-2 py-1 text-[11px] outline-none transition focus-visible:ring-2 focus-visible:ring-indigo-500/30";
const fieldClass = "h-8 w-full rounded-md border border-slate-200 bg-white px-2 text-[12px] text-slate-700 outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-200";
const areaClass = "min-h-[56px] w-full rounded-md border border-slate-200 bg-white p-2 text-[12px] text-slate-700 outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-200";
const labelClass = "grid gap-1 text-[11px] text-slate-500 dark:text-slate-400";

function linesToText(values: string[]): string {
  return values.join("\n");
}
function textToLines(value: string): string[] {
  return value.split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
}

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
  const [selectedNodeId, setSelectedNodeId] = createSignal<string | null>(null);
  const [tab, setTab] = createSignal<"draft" | "versions" | "runs">("draft");
  const [validation, setValidation] = createSignal<WebAutoValidationResult | null>(null);
  const [message, setMessage] = createSignal("");
  const [error, setError] = createSignal("");
  const [versionInput, setVersionInput] = createSignal(initial.manifest.version);
  const [busy, setBusy] = createSignal(false);
  const [draftRevision, setDraftRevision] = createSignal(0);
  const [fullscreen, setFullscreen] = createSignal(false);
  let pageRoot: HTMLDivElement | undefined;
  let saveTimer: ReturnType<typeof setTimeout> | undefined;

  const flow = () => project().draft.flow;
  const selectedNode = createMemo(() => flow().nodes.find((node) => node.node_id === selectedNodeId()));
  const currentVersion = () => project().current?.version ?? null;
  const issues = () => validation()?.issues ?? [];
  const versionEntries = () => Object.entries(project().versions).sort(([left], [right]) => right.localeCompare(left, undefined, {numeric: true}));

  const markChanged = () => setDraftRevision((value) => value + 1);

  const handleFullscreenChange = () => setFullscreen(document.fullscreenElement === pageRoot);
  const toggleFullscreen = async () => {
    try {
      if (document.fullscreenElement === pageRoot) await document.exitFullscreen();
      else if (pageRoot) await pageRoot.requestFullscreen();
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
    if (pageRoot && document.fullscreenElement === pageRoot) void document.exitFullscreen().catch(() => undefined);
  });

  const workspacePath = () => props.workspace.path[0] || undefined;
  const saveProjectToWorkspace = async (current: WebAutoProject) => {
    await serverApiClient.plugins.save({
      body: {plugin_id: current.manifest.id, workspace_path: workspacePath(), data: current as unknown as Record<string, unknown>},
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
    const result = saveWebAutoDraft(current, current.draft.flow, current.draft.meta.draft_rev);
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
    setSelectedNodeId(next.draft.flow.nodes[0]?.node_id ?? null);
    setValidation(next.draft.meta.last_validation ?? null);
    setVersionInput(next.manifest.version);
    setTab("draft");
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
      if (formMode() === "create" || !formFlowId()) {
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
      next.draft.flow = {...next.draft.flow, flow_name: trimmed};
      next.draft.meta = {...next.draft.meta, updated_at: new Date().toISOString()};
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
      await serverApiClient.plugins.remove({plugin_id: id, query: {workspace_path: workspacePath()}});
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
      saveTimer = setTimeout(() => void persistDraft(), 600);
    },
  );
  onCleanup(() => clearTimeout(saveTimer));

  const updateFlow = (updater: (current: WebAutoFlow) => WebAutoFlow) => {
    setProject((current) => ({...current, draft: {...current.draft, flow: updater(current.draft.flow)}}));
    markChanged();
  };

  const updateFlowName = (name: string) => {
    setProject((current) => ({
      ...current,
      manifest: {...current.manifest, name: name.trim() || current.manifest.name},
      draft: {...current.draft, flow: {...current.draft.flow, flow_name: name.trim() || current.draft.flow.flow_name}},
    }));
    markChanged();
  };

  const updateVersion = (value: string) => {
    setVersionInput(value);
    setProject((current) => ({
      ...current,
      manifest: {...current.manifest, version: value},
      draft: {...current.draft, flow: {...current.draft.flow, version: value}},
    }));
    markChanged();
  };

  const updateSpeed = (patch: Partial<WebAutoFlow["speed"]>) => {
    updateFlow((current) => ({...current, speed: {...current.speed, ...patch}}));
  };
  const updateSession = (patch: Partial<WebAutoFlow["session_persistence"]>) => {
    updateFlow((current) => ({...current, session_persistence: {...current.session_persistence, ...patch}}));
  };
  const updateNode = (id: string, patch: Partial<WebAutoNode>) => {
    updateFlow((current) => ({
      ...current,
      nodes: current.nodes.map((node) => node.node_id === id ? {...node, ...patch} : node),
    }));
  };
  const addNode = () => {
    const node = defaultNode(flow().nodes.length + 1);
    node.node_id = nextNodeId(flow());
    updateFlow((current) => ({...current, nodes: [...current.nodes, node]}));
    setSelectedNodeId(node.node_id);
  };
  const removeNode = (id: string) => {
    updateFlow((current) => ({...current, nodes: current.nodes.filter((node) => node.node_id !== id)}));
    const remaining = flow().nodes;
    if (selectedNodeId() === id) setSelectedNodeId(remaining.find((node) => node.node_id !== id)?.node_id ?? null);
  };
  const moveNode = (id: string, delta: number) => {
    updateFlow((current) => {
      const index = current.nodes.findIndex((node) => node.node_id === id);
      const target = index + delta;
      if (index < 0 || target < 0 || target >= current.nodes.length) return current;
      const nodes = [...current.nodes];
      const [item] = nodes.splice(index, 1);
      nodes.splice(target, 0, item);
      return {...current, nodes};
    });
  };

  const runValidation = () => {
    const version = versionInput().trim();
    const manifest = {...project().manifest, version};
    const flowValue = {...flow(), version};
    const result = validateFlow(flowValue, manifest);
    setValidation(result);
    const next = {...project(), manifest, draft: {...project().draft, flow: flowValue, meta: {...project().draft.meta, last_validation: result}}};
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
    const flowValue = {...flow(), version};
    if (project().versions[version]) {
      setError(`版本已存在且不可覆盖: ${version}`);
      return;
    }
    const result = validateFlow(flowValue, manifest);
    setValidation(result);
    if (!result.valid) {
      setError(t("webAuto.invalid", "校验未通过"));
      return;
    }
    setBusy(true);
    setError("");
    try {
      const hash = await computeFlowHash(manifest, flowValue);
      const next = publishWebAutoVersion(project(), flowValue, manifest, version, hash);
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
    setVersionInput(next.manifest.version);
    setError("");
    setMessage(`${t("webAuto.current", "当前")}: ${version}`);
  };

  return (
    <div ref={pageRoot} class={`flex min-h-0 flex-1 flex-col ${fullscreen() ? "h-screen w-screen bg-white dark:bg-slate-950" : ""}`}>
      <Show when={view() === "editor"} fallback={(
        <Show when={view() === "form"} fallback={(
          <FlowList
            workspace={props.workspace}
            flows={flowList()}
            onCreate={createFlow}
            onOpen={(id) => void openFlow(id)}
            onDelete={(id) => void deleteFlow(id)}
            fullscreen={fullscreen()}
            onToggleFullscreen={() => void toggleFullscreen()}
          />
        )}>
          <FlowForm mode={formMode()} initialName={formName()} workspace={props.workspace} onSave={(name) => void saveFlowForm(name)} onCancel={() => setView("list")}/>
        </Show>
      )}>
        <div class="flex min-h-0 flex-1 flex-col">
          <header class="flex shrink-0 flex-wrap items-center gap-2 border-b border-slate-200 px-3 py-2 dark:border-slate-800">
            <button type="button" onClick={() => { void persistDraft(); void refreshFlows(); setView("list"); }} class={pageButton}>← {t("webAuto.flowList", "流程列表")}</button>
            <button type="button" onClick={() => void toggleFullscreen()} aria-label={fullscreen() ? t("webAuto.exitFullscreen", "退出全屏") : t("webAuto.fullscreen", "全屏")} title={fullscreen() ? t("webAuto.exitFullscreen", "退出全屏") : t("webAuto.fullscreen", "全屏")} class="grid h-7 w-7 place-items-center rounded-md border border-slate-200 text-[13px] text-slate-500 outline-none transition hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-indigo-500/30 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800">{fullscreen() ? "⤢" : "⛶"}</button>
            <div class="min-w-0 flex-1">
              <div class="truncate text-[13px] font-semibold text-slate-700 dark:text-slate-200">{flow().flow_name || project().manifest.name}</div>
              <div class="truncate text-[10px] text-slate-400 dark:text-slate-500">{project().manifest.id} · {t("webAuto.saveDraftHint", "草稿会自动保存")}</div>
              <div class="truncate text-[10px] text-slate-400 dark:text-slate-500">{t("webAuto.workspace", "工作目录")}: {props.workspace.name?.trim() || props.workspace.path[0] || props.workspace.id}</div>
            </div>
            <label class="flex items-center gap-1 text-[11px] text-slate-500 dark:text-slate-400">
              {t("webAuto.version", "版本")}
              <input aria-label={t("webAuto.version", "版本")} value={versionInput()} onInput={(event) => updateVersion(event.currentTarget.value)} class="h-7 w-20 rounded-md border border-slate-200 bg-white px-1.5 text-[11px] text-slate-700 outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-200"/>
            </label>
            <button type="button" onClick={() => void persistDraft()} class={pageButton}>{t("webAuto.save", "保存草稿")}</button>
            <button type="button" onClick={runValidation} class={pageButton}>{t("webAuto.validate", "校验")}</button>
            <button type="button" onClick={() => void publish()} disabled={busy()} class={primaryButton}>{t("webAuto.publish", "发布")}</button>
          </header>

          <div role="tablist" aria-label={t("webAuto.title", "Web 自动化流程")} class="no-scrollbar flex shrink-0 items-center gap-1 overflow-x-auto border-b border-slate-200 px-3 py-1.5 dark:border-slate-800">
            <button type="button" role="tab" aria-selected={tab() === "draft" ? "true" : "false"} onClick={() => setTab("draft")} class={`${tabButton} ${tab() === "draft" ? "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300" : "text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"}`}>{t("webAuto.tab.draft", "流程")}</button>
            <button type="button" role="tab" aria-selected={tab() === "versions" ? "true" : "false"} onClick={() => setTab("versions")} class={`${tabButton} ${tab() === "versions" ? "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300" : "text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"}`}>{t("webAuto.tab.versions", "版本")}</button>
            <button type="button" role="tab" aria-selected={tab() === "runs" ? "true" : "false"} onClick={() => setTab("runs")} class={`${tabButton} ${tab() === "runs" ? "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300" : "text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"}`}>{t("webAuto.tab.runs", "运行记录")}</button>
            <span class="ml-auto shrink-0 text-[10px] text-slate-400">{validation()?.valid ? "✓" : validation() ? "!" : "·"} rev {project().draft.meta.draft_rev}</span>
          </div>

          <Show when={error()}><p role="alert" class="m-0 shrink-0 border-b border-red-200 bg-red-50 px-3 py-1.5 text-[11px] text-red-600 dark:border-red-500/20 dark:bg-red-500/10 dark:text-red-300">{error()}</p></Show>
          <Show when={message()}><p class="m-0 shrink-0 border-b border-slate-200 px-3 py-1.5 text-[11px] text-slate-500 dark:border-slate-800 dark:text-slate-400">{message()}</p></Show>
          <Show when={issues().length > 0}>
            <div class="max-h-32 shrink-0 overflow-y-auto border-b border-amber-200 bg-amber-50/70 px-3 py-1.5 dark:border-amber-500/20 dark:bg-amber-500/10">
              <For each={issues()}>{(item) => <p class={`m-0 py-0.5 text-[10px] ${item.severity === "error" ? "text-red-600 dark:text-red-300" : "text-amber-700 dark:text-amber-300"}`}>{item.path}: {item.message}</p>}</For>
            </div>
          </Show>

          <div class="min-h-0 flex-1 overflow-y-auto p-3">
            <Show when={tab() === "draft"}>
              <div class="grid gap-3">
                <label class={labelClass}>{t("webAuto.flowName", "流程名称")}
                  <input aria-label={t("webAuto.flowName", "流程名称")} value={flow().flow_name} onInput={(event) => updateFlowName(event.currentTarget.value)} class={fieldClass}/>
                </label>
                <label class={labelClass}>{t("webAuto.flowDescription", "流程描述")}
                  <textarea rows="2" class={areaClass} value={flow().description} onInput={(event) => updateFlow((current) => ({...current, description: event.currentTarget.value}))}/>
                </label>
                <label class={labelClass}>{t("webAuto.webUrl", "流程入口 URL")}
                  <input class={fieldClass} placeholder="https://example.com" value={flow().web_url} onInput={(event) => updateFlow((current) => ({...current, web_url: event.currentTarget.value}))}/>
                </label>

                <section class="grid gap-2">
                  <h2 class="m-0 text-[12px] font-semibold text-slate-700 dark:text-slate-200">{t("webAuto.speed", "执行速度")}</h2>
                  <div class="grid grid-cols-3 gap-2">
                    <label class={labelClass}>{t("webAuto.speedMultiplier", "速度倍率")}<input type="number" min="0.1" step="0.1" class={fieldClass} value={flow().speed.speed} onInput={(event) => updateSpeed({speed: Number(event.currentTarget.value) || 1})}/></label>
                    <label class={labelClass}>{t("webAuto.actionDelayMs", "动作延迟 ms")}<input type="number" min="0" class={fieldClass} value={flow().speed.action_delay_ms} onInput={(event) => updateSpeed({action_delay_ms: Math.max(0, Number(event.currentTarget.value) || 0)})}/></label>
                    <label class={labelClass}>{t("webAuto.afterDelayMs", "收口延迟 ms")}<input type="number" min="0" class={fieldClass} value={flow().speed.after_delay_ms} onInput={(event) => updateSpeed({after_delay_ms: Math.max(0, Number(event.currentTarget.value) || 0)})}/></label>
                  </div>
                </section>

                <section class="grid gap-2 rounded-lg border border-slate-200 p-2 dark:border-slate-700">
                  <h2 class="m-0 text-[12px] font-semibold text-slate-700 dark:text-slate-200">{t("webAuto.sessionPersistence", "会话持久化")}</h2>
                  <label class={labelClass}>{t("webAuto.storageDir", "保存目录")}<input class={fieldClass} value={flow().session_persistence.storage_dir} onInput={(event) => updateSession({storage_dir: event.currentTarget.value})}/></label>
                  <label class={labelClass}>{t("webAuto.cookieTtl", "Cookie 有效期（秒）")}<input type="number" min="0" class={fieldClass} value={flow().session_persistence.cookie_ttl_seconds} onInput={(event) => updateSession({cookie_ttl_seconds: Math.max(0, Number(event.currentTarget.value) || 0)})}/></label>
                  <label class={labelClass}>{t("webAuto.domainAllowlist", "默认域名白名单（每行一个）")}<textarea rows="2" class={areaClass} value={linesToText(flow().session_persistence.default_domain_allowlist)} onInput={(event) => updateSession({default_domain_allowlist: textToLines(event.currentTarget.value)})}/></label>
                  <label class="flex items-center gap-2 text-[11px] text-slate-600 dark:text-slate-300"><input type="checkbox" checked={flow().session_persistence.atomic_write} onChange={(event) => updateSession({atomic_write: event.currentTarget.checked})}/>{t("webAuto.atomicWrite", "原子写入")}</label>
                </section>

                <section class="grid gap-2">
                  <div class="flex items-center justify-between gap-2">
                    <h2 class="m-0 text-[12px] font-semibold text-slate-700 dark:text-slate-200">{t("webAuto.nodes", "节点")} ({flow().nodes.length})</h2>
                    <button type="button" onClick={addNode} class={primaryButton}>+ {t("webAuto.addNode", "添加节点")}</button>
                  </div>
                  <div class="grid gap-1.5">
                    <For each={flow().nodes}>{(node, index) => (
                      <div class={`flex min-w-0 items-center gap-1 rounded-lg border transition ${selectedNodeId() === node.node_id ? "border-indigo-300 bg-indigo-50/60 dark:border-indigo-500/40 dark:bg-indigo-500/10" : "border-slate-200 dark:border-slate-700"}`}>
                        <button type="button" onClick={() => setSelectedNodeId(node.node_id)} class="flex min-w-0 flex-1 items-center gap-2 px-2 py-1.5 text-left outline-none">
                          <span class="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500"/>
                          <span class="grid min-w-0">
                            <span class="truncate text-[11px] font-medium text-slate-700 dark:text-slate-200">{node.node_name}</span>
                            <span class="truncate text-[10px] text-slate-400">{node.node_id}{node.url ? ` · ${node.url}` : ""}</span>
                          </span>
                        </button>
                        <button type="button" aria-label={t("webAuto.moveUp", "上移")} title={t("webAuto.moveUp", "上移")} disabled={index() === 0} onClick={() => moveNode(node.node_id, -1)} class="grid h-6 w-6 shrink-0 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-slate-100 disabled:opacity-30 dark:hover:bg-slate-800">↑</button>
                        <button type="button" aria-label={t("webAuto.moveDown", "下移")} title={t("webAuto.moveDown", "下移")} disabled={index() === flow().nodes.length - 1} onClick={() => moveNode(node.node_id, 1)} class="grid h-6 w-6 shrink-0 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-slate-100 disabled:opacity-30 dark:hover:bg-slate-800">↓</button>
                        <button type="button" aria-label={t("webAuto.delete", "删除")} title={t("webAuto.delete", "删除")} onClick={() => removeNode(node.node_id)} class="mr-1 grid h-6 w-6 shrink-0 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-red-50 hover:text-red-500 focus-visible:ring-2 focus-visible:ring-red-500/30 dark:hover:bg-red-500/10">×</button>
                      </div>
                    )}</For>
                  </div>
                </section>

                <Show when={selectedNode()} fallback={<p class="m-0 rounded-lg border border-dashed border-slate-200 p-3 text-center text-[11px] text-slate-400 dark:border-slate-700">{t("webAuto.selectNode", "选择一个节点进行编辑")}</p>}>
                  {(node) => (
                    <section class="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
                      <NodeEditor node={node()} onChange={(patch) => updateNode(node().node_id, patch)} onRemove={() => removeNode(node().node_id)}/>
                    </section>
                  )}
                </Show>
              </div>
            </Show>

            <Show when={tab() === "versions"}>
              <div class="grid gap-2">
                <Show when={versionEntries().length === 0}><p class="m-0 rounded-lg border border-dashed border-slate-200 p-4 text-center text-[11px] text-slate-400 dark:border-slate-700">{t("webAuto.noVersions", "暂无已发布版本")}</p></Show>
                <For each={versionEntries()}>{([version, snapshot]) => (
                  <article class="grid gap-1.5 rounded-lg border border-slate-200 p-2 dark:border-slate-700">
                    <div class="flex items-center gap-2">
                      <strong class="text-[12px] text-slate-700 dark:text-slate-200">v{version}</strong>
                      <Show when={currentVersion() === version}><span class="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300">{t("webAuto.current", "当前")}</span></Show>
                      <button type="button" onClick={() => void activateVersion(version)} disabled={currentVersion() === version} class={`${pageButton} ml-auto h-6 px-1.5 text-[10px]`}>{t("webAuto.activate", "切换")}</button>
                    </div>
                    <div class="text-[10px] text-slate-400">{snapshot.manifest.name} · {snapshot.flow.nodes.length} nodes</div>
                    <code class="break-all rounded bg-slate-50 px-1.5 py-1 text-[10px] text-slate-500 dark:bg-slate-800/60 dark:text-slate-400">{snapshot.checksum}</code>
                  </article>
                )}</For>
              </div>
            </Show>

            <Show when={tab() === "runs"}>
              <div class="grid gap-2">
                <Show when={project().runs.length === 0}><p class="m-0 rounded-lg border border-dashed border-slate-200 p-4 text-center text-[11px] text-slate-400 dark:border-slate-700">{t("webAuto.noRuns", "暂无运行记录")}</p></Show>
                <For each={project().runs}>{(run) => (
                  <article class="grid gap-1 rounded-lg border border-slate-200 p-2 dark:border-slate-700">
                    <div class="flex items-center gap-2">
                      <span class="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600 dark:bg-slate-800 dark:text-slate-300">{run.receipt.status}</span>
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
