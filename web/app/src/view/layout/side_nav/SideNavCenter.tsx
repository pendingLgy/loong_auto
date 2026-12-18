import {createEffect, createMemo, createSignal, onCleanup, onSettled, Show} from "solid-js";
import {useNavigate, useParams} from "@solidjs/router";

import {Menu, type MenuItem, type WorkspaceSaveData} from "@loong/ui";
import type {SessionResponse, WorkspaceResponse} from "@loong/web-api";

import {MoreIcon} from "../../../assets/icons/MoreIcon";
import {FolderIcon} from "../../../assets/icons/FolderIcon";
import {FolderOpenIcon} from "../../../assets/icons/FolderOpenIcon";
import {PlusIcon} from "../../../assets/icons/PlusIcon";
import {useLocaleContext} from "../../../context/LocaleContext";
import {useLoginContext} from "../../../context/LoginContext";
import {useServerContext} from "../../../context/ServerContext";
import {useSessionContext} from "../../../context/SessionContext";
import {ProjectDialog} from "../../project/ProjectDialog";
import {EVENT_NAMES, appEvents} from "../../../event-bus";
import {emitWorkspaceCreateChat} from "../../../event-bus/app-events";

/** 左侧导航中间区域：新对话、工作区与扩展内容。 */
export function SideNavCenter() {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
  const {loginSession} = useLoginContext();
  const {sessionLoadFunc, sessionClearFunc, sessionOpenFunc} = useSessionContext();
  const navigate = useNavigate();
  const params = useParams<{conversationId?: string}>();
  const [workspaceValue, setWorkspaceValue] = createSignal("");
  const [workspaces, setWorkspaces] = createSignal<WorkspaceResponse[]>([]);
  const [sessionsByWorkspace, setSessionsByWorkspace] = createSignal<Record<string, SessionResponse[]>>({});
  const [workspaceLoading, setWorkspaceLoading] = createSignal(false);
  const [workspaceError, setWorkspaceError] = createSignal<string | null>(null);
  const [projectOpen, setProjectOpen] = createSignal(false);
  const [editingWorkspace, setEditingWorkspace] = createSignal<WorkspaceResponse | null>(null);
  const [workspaceMenu, setWorkspaceMenu] = createSignal<WorkspaceResponse | null>(null);
  const [expandedKeys, setExpandedKeys] = createSignal<string[]>([]);

  const menuValue = () => params.conversationId
    ? `session:${params.conversationId}`
    : workspaceValue();

  createEffect(
    () => ({
      conversationId: params.conversationId,
      workspaces: workspaces(),
      sessions: sessionsByWorkspace(),
    }),
    ({conversationId, workspaces, sessions}) => {
      if (!conversationId) return;

      const workspace = workspaces.find((item) =>
        (sessions[item.id] ?? []).some((session) =>
          (session.session_id || session.id) === conversationId));
      if (!workspace) return;

      setExpandedKeys((current) => current.includes(workspace.id)
        ? current
        : [...current, workspace.id]);
    },
  );

  const workspaceItems = createMemo<MenuItem[]>(() => workspaces().map((workspace) => {
    const label = workspace.name?.trim() || workspace.path[0] || workspace.id;
    const open = () => workspaceMenu()?.id === workspace.id;
    const expanded = () => expandedKeys().includes(workspace.id);
    return {
      key: workspace.id,
      icon: (
        <Show
          when={expanded()}
          fallback={<FolderIcon class="h-3.5 w-3.5" />}
        >
          <FolderOpenIcon class="h-3.5 w-3.5" />
        </Show>
      ),
      itemClass: "group relative",
      children: (sessionsByWorkspace()[workspace.id] ?? []).map((session) => ({
        key: `session:${session.session_id || session.id}`,
        label: session.session_title?.trim() || session.session_id || session.id,
      })),
      slot: (
        <span class="flex w-full min-w-0 items-center gap-2">
          <span class="min-w-0 flex-1 truncate">{label}</span>
          <span
            class={`flex shrink-0 items-center gap-1 text-slate-400 transition-opacity duration-150 group-hover:opacity-100 group-focus-within:opacity-100 dark:text-slate-500 ${
              open() ? "opacity-100" : "opacity-0"
            }`}
          >
            <button
              type="button"
              aria-label={t("workspace.more", "更多")}
              onClick={(event) => {
                event.stopPropagation();
                setWorkspaceMenu(workspace);
              }}
              onPointerDown={(event) => event.stopPropagation()}
              class="grid h-5 w-5 place-items-center rounded outline-none hover:bg-slate-200/70 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:hover:bg-slate-700"
            >
              <MoreIcon class="h-3.5 w-3.5"/>
            </button>
            <button
              type="button"
              aria-label={t("chat.newConversation", "新建对话")}
              title={t("chat.newConversation", "新建对话")}
              onClick={(event) => {
                event.stopPropagation();
                emitWorkspaceCreateChat(workspace);
                navigate("/");
              }}
              onPointerDown={(event) => event.stopPropagation()}
              class="grid h-5 w-5 place-items-center rounded outline-none hover:bg-slate-200/70 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:hover:bg-slate-700"
            >
              <PlusIcon class="h-3.5 w-3.5"/>
            </button>
          </span>

          <Show when={open()}>
            <div
              class="fixed inset-0 z-40"
              aria-hidden="true"
              onClick={(event) => {
                event.stopPropagation();
                setWorkspaceMenu(null);
              }}
            />
            <div class="absolute right-0 top-full z-50 mt-1 w-32 rounded-lg border border-slate-200 bg-white p-1 shadow-lg dark:border-slate-700 dark:bg-slate-900">
              <button
                type="button"
                role="menuitem"
                onClick={(event) => {
                  event.stopPropagation();
                  setWorkspaceMenu(null);
                  startEdit(workspace);
                }}
                class="flex h-8 w-full items-center rounded-md px-2 text-left text-[12px] text-slate-600 outline-none transition hover:bg-slate-100 focus-visible:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800 dark:focus-visible:bg-slate-800"
              >
                {t("workspace.edit", "编辑")}
              </button>
              <button
                type="button"
                role="menuitem"
                onClick={(event) => {
                  event.stopPropagation();
                  setWorkspaceMenu(null);
                  void removeWorkspace(workspace);
                }}
                class="flex h-8 w-full items-center rounded-md px-2 text-left text-[12px] text-red-600 outline-none transition hover:bg-red-50 focus-visible:bg-red-50 dark:text-red-400 dark:hover:bg-red-500/10 dark:focus-visible:bg-red-500/10"
              >
                {t("workspace.remove", "移除")}
              </button>
            </div>
          </Show>
        </span>
      ),
    };
  }));

  const refreshWorkspaceSessions = async (workspaceId: string) => {
    if (!workspaceId || !loginSession()) return;

    try {
      const result = await serverApiClient.session.list({
        workspace_id: workspaceId,
        page: 1,
        page_size: 100,
      });
      setSessionsByWorkspace((current) => ({
        ...current,
        [workspaceId]: result.rows ?? [],
      }));
    } catch (reason) {
      setWorkspaceError(reason instanceof Error ? reason.message : String(reason));
    }
  };

  const loadWorkspaces = async () => {
    if (!loginSession()) {
      setWorkspaces([]);
      setSessionsByWorkspace({});
      setWorkspaceValue("");
      sessionClearFunc();
      return;
    }
    setWorkspaceLoading(true);
    setWorkspaceError(null);
    try {
      const result = await serverApiClient.workspace.list({page: 1, page_size: 100});
      const rows = result.rows ?? [];
      setWorkspaces(rows);
      const next = rows.some((workspace) => workspace.id === workspaceValue())
        ? workspaceValue() : rows[0]?.id ?? "";
      setWorkspaceValue(next);

      const sessionEntries = await Promise.all(rows.map(async (workspace) => {
        const sessions = await serverApiClient.session.list({
          workspace_id: workspace.id,
          page: 1,
          page_size: 100,
        });
        return [workspace.id, sessions.rows ?? []] as const;
      }));
      setSessionsByWorkspace(Object.fromEntries(sessionEntries));
    } catch (reason) {
      setWorkspaceError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setWorkspaceLoading(false);
    }

    
  };

  let mounted = false;
  let firstSessionEffect = true;

  createEffect(
    () => loginSession(),
    (value) => {
      const initial = firstSessionEffect;
      firstSessionEffect = false;
      if (initial || !mounted) return;
      if (!value) {
        setWorkspaces([]);
        setSessionsByWorkspace({});
        setWorkspaceValue("");
        sessionClearFunc();
        setWorkspaceError(null);
        return;
      }
      void loadWorkspaces();
    },
  );

  const startEdit = (workspace: WorkspaceResponse) => {
    setEditingWorkspace(workspace);
    setProjectOpen(true);
  };

  const removeWorkspace = async (workspace: WorkspaceResponse) => {
    try {
      await serverApiClient.workspace.remove({id: workspace.id});
      await loadWorkspaces();
    } catch (reason) {
      setWorkspaceError(reason instanceof Error ? reason.message : String(reason));
    }
  };

  const saveWorkspace = async (data: WorkspaceSaveData) => {
    const editing = editingWorkspace();
    const saved = editing
      ? await serverApiClient.workspace.update({
        id: editing.id,
        body: {name: data.name, path: data.paths},
      })
      : await serverApiClient.workspace.create({
        body: {
          name: data.name,
          path: data.paths,
        }
      });
    await loadWorkspaces();
    setWorkspaceValue(saved.id);
    void sessionLoadFunc(saved.id);
    setEditingWorkspace(null);
  };

  const off = appEvents.on(
    EVENT_NAMES.workspace.refreshSessions,
    ({workspaceId}) => {
      void refreshWorkspaceSessions(workspaceId);
    },
  );

  onSettled(() => {
    mounted = true;
    if (loginSession()) void loadWorkspaces();

  });


  onCleanup(off);

  return (
    <>
      <div class="flex min-h-0 min-w-[200px] flex-1 flex-col gap-4 overflow-hidden p-4">
        <button
          type="button"
          onClick={() => {
              emitWorkspaceCreateChat(null);
              navigate("/")
            }
          }
          class="inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-md border border-indigo-200 bg-indigo-50 px-3 text-[13px] font-medium text-indigo-600 outline-none transition hover:bg-indigo-100 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:border-indigo-500/30 dark:bg-indigo-500/10 dark:text-indigo-300 dark:hover:bg-indigo-500/20"
        >
          <span class="text-base leading-none" aria-hidden="true">+</span>
          {t("chat.newConversation", "新对话")}
        </button>

        <div class="shrink-0 border-t border-slate-200 dark:border-slate-800"/>

        <div
          class="flex h-7 shrink-0 items-center justify-between px-1 text-[12px] font-medium uppercase tracking-[0.08em] text-slate-400 dark:text-slate-500">
          <span>{t("workspace.title", "工作区")}</span>
          <div class="flex shrink-0 items-center gap-0.5">
            <button
              type="button"
              aria-label={t("workspace.more", "更多")}
              title={t("workspace.more", "更多")}
              class="grid h-6 w-6 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            >
              <MoreIcon class="h-3.5 w-3.5"/>
            </button>
            <button
              type="button"
              onClick={(event) => {
                event.currentTarget.blur();
                setEditingWorkspace(null);
                setProjectOpen(true);
              }}
              aria-label={t("workspace.add", "新建工作区")}
              title={t("workspace.add", "新建工作区")}
              class="grid h-6 w-6 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            >
              <PlusIcon class="h-3.5 w-3.5"/>
            </button>
          </div>
        </div>
        <Show when={workspaceLoading()}>
          <p class="m-0 px-2 text-[12px] text-slate-400 dark:text-slate-500">
            {t("workspace.loading", "加载中…")}
          </p>
        </Show>
        <div class={`min-h-0 flex-1 pr-1 ${workspaceMenu() ? "overflow-visible" : "overflow-y-auto"}`}>
          <Show when={!workspaceLoading()}>
            <Menu
              items={workspaceItems()}
              value={menuValue()}
              expandedKeys={expandedKeys()}
              onExpandedChange={setExpandedKeys}
              onSelect={(id) => {
                if (id.startsWith("session:")) {
                  const sessionId = id.slice("session:".length);
                  const session = Object.values(sessionsByWorkspace())
                    .flat()
                    .find((item) => (item.session_id || item.id) === sessionId);
                  if (session) sessionOpenFunc(session);
                  navigate(`/chat/${sessionId}`);
                  return;
                }
                setWorkspaceValue(id);
                void sessionLoadFunc(id);
              }}
              class="!overflow-visible"
            />
          </Show>
          <Show when={!workspaceLoading() && !workspaceError() && workspaces().length === 0}>
            <p class="m-0 px-2 text-[12px] text-slate-400 dark:text-slate-500">
              {t("workspace.empty", "暂无工作区")}
            </p>
          </Show>
          <Show when={workspaceError()}>
            <p role="alert" class="m-0 px-2 text-[12px] text-red-600 dark:text-red-400">
              {workspaceError()}
            </p>
          </Show>
        </div>
      </div>

      <ProjectDialog
        open={projectOpen()}
        onOpenChange={(open) => {
          setProjectOpen(open);
          if (!open) setEditingWorkspace(null);
        }}
        initialData={editingWorkspace()
          ? {
            name: editingWorkspace()?.name ?? "",
            paths: editingWorkspace()?.path ?? [],
          }
          : undefined}
        onSave={saveWorkspace}
      />
    </>
  );
}
