import {For, Show, createEffect, createSignal, onSettled} from "solid-js";
import {createEventListener} from "@solid-primitives/event-listener";
import type {WorkspaceResponse} from "@loong/web-api";

import {PlusIcon} from "../../assets/icons/PlusIcon";
import {useLocaleContext} from "../../context/LocaleContext";
import {useServerContext} from "../../context/ServerContext";
import {ProjectDialog} from "../project/ProjectDialog";
import {toErrorMessage} from "../../runtime/http/http-client";

export interface WorkspaceSelectorProps {
  workspaces?: WorkspaceResponse[];
  value?: string;
  onSelect?: (workspace: WorkspaceResponse) => void;
}

/** 会话输入区的工作区选择按钮与上拉菜单。 */
export function WorkspaceSelector(props: WorkspaceSelectorProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
  const [workspaces, setWorkspaces] = createSignal<WorkspaceResponse[]>([]);
  const [selected, setSelected] = createSignal<WorkspaceResponse | null>(null);
  const [open, setOpen] = createSignal(false);
  const [loading, setLoading] = createSignal(false);
  const [error, setError] = createSignal<string | null>(null);
  const [search, setSearch] = createSignal("");
  const [dialogOpen, setDialogOpen] = createSignal(false);
  let root: HTMLDivElement | undefined;

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await serverApiClient.workspace.list({page: 1, page_size: 100});
      const rows = result.rows ?? [];
      setWorkspaces(rows);
      const match = rows.find((workspace) => workspace.id === props.value);
      if (match) setSelected(match);
    } catch (reason) {
      setError(toErrorMessage(reason));
    } finally {
      setLoading(false);
    }
  };

  onSettled(() => {
    if (props.workspaces?.length) {
      setWorkspaces(props.workspaces);
      return;
    }
    void load();
  });

  createEffect(
    () => props.workspaces,
    (value) => {
      if (value?.length) setWorkspaces(value);
    },
  );

  createEffect(
    () => props.value,
    (value: string | undefined) => {
      if (!value) return;
      const match = workspaces().find((workspace) => workspace.id === value);
      if (match) setSelected(match);
    },
  );

  createEventListener(
    () => open() ? document : undefined,
    "pointerdown",
    (event) => {
      if (root && !root.contains(event.target as Node)) setOpen(false);
    },
    {capture: true},
  );

  const filtered = () => {
    const value = search().trim().toLowerCase();
    if (!value) return workspaces();
    return workspaces().filter((workspace) =>
      (workspace.name?.trim() || "").toLowerCase().includes(value)
      || workspace.path.join("/").toLowerCase().includes(value)
      || workspace.id.toLowerCase().includes(value));
  };

  const label = () => {
    const workspace = selected();
    if (!workspace) return t("workspace.select", "选择工作区");
    return workspace.name?.trim() || workspace.path[0] || workspace.id;
  };

  return (
    <>
    <div ref={root} class="relative min-w-0">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-label={label()}
        aria-haspopup="menu"
        aria-expanded={open() ? "true" : "false"}
        title={label()}
        class="inline-flex h-9 max-w-40 min-w-0 items-center gap-1 rounded-lg px-2 text-[14px] text-slate-500 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
      >
        <span class="truncate">{label()}</span>
        <span class="shrink-0 text-[9px] opacity-60" aria-hidden="true">▴</span>
      </button>

      <Show when={open()}>
        <div
          class="fixed inset-0 z-[55]"
          aria-hidden="true"
          onClick={() => setOpen(false)}
        />
        <div
          role="menu"
          class="absolute bottom-full left-0 z-[60] mb-1 w-60 rounded-lg border border-slate-200 bg-white p-1 shadow-lg dark:border-slate-700 dark:bg-slate-900"
        >
          <div class="flex items-center justify-between gap-2 px-2 py-1">
            <p class="m-0 text-[14px] font-medium uppercase tracking-[0.08em] text-slate-400 dark:text-slate-500">
              {t("workspace.title", "工作区")}
            </p>
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                setDialogOpen(true);
              }}
              aria-label={t("workspace.add", "新建工作区")}
              title={t("workspace.add", "新建工作区")}
              class="grid h-6 w-6 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            >
              <PlusIcon class="h-4 w-4" />
            </button>
          </div>

          <input
            value={search()}
            onInput={(event) => setSearch(event.currentTarget.value)}
            placeholder={t("workspace.search", "搜索工作区…")}
            aria-label={t("workspace.search", "搜索工作区…")}
            class="mb-1 h-8 w-full rounded-md border border-slate-200 bg-transparent px-2 text-[13px] text-slate-700 outline-none placeholder:text-slate-400 focus:border-indigo-400 dark:border-slate-700 dark:text-slate-200"
          />

          <Show when={!loading()} fallback={(
            <p class="m-0 px-2 py-2 text-[13px] text-slate-400 dark:text-slate-500">
              {t("workspace.loading", "加载中…")}
            </p>
          )}>
            <Show when={error()}>
              <p role="alert" class="m-0 px-2 py-2 text-[13px] text-red-600 dark:text-red-400">
                {error()}
              </p>
            </Show>

            <Show
              when={filtered().length}
              fallback={(
                <p class="m-0 px-2 py-2 text-[13px] text-slate-400 dark:text-slate-500">
                  {search().trim()
                    ? t("workspace.noMatch", "未找到匹配的工作区")
                    : t("workspace.empty", "暂无工作区")}
                </p>
              )}
            >
              <For each={filtered()}>
                {(workspace) => {
                  const name = workspace.name?.trim() || workspace.path[0] || workspace.id;
                  return (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setSelected(workspace);
                        setOpen(false);
                        props.onSelect?.(workspace);
                      }}
                      class={`flex h-9 w-full items-center justify-between gap-2 rounded-md px-2 text-left text-[13px] outline-none transition focus-visible:bg-slate-100 dark:focus-visible:bg-slate-800 ${
                        selected()?.id === workspace.id
                          ? "bg-slate-100 text-slate-900 dark:bg-slate-800 dark:text-slate-100"
                          : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                      }`}
                    >
                      <span class="min-w-0 truncate">{name}</span>
                      <Show when={selected()?.id === workspace.id}>
                        <span class="shrink-0 text-indigo-500" aria-hidden="true">✓</span>
                      </Show>
                    </button>
                  );
                }}
              </For>
            </Show>
          </Show>
        </div>
      </Show>
    </div>

    <ProjectDialog
      open={dialogOpen()}
      onOpenChange={setDialogOpen}
      onSave={async (data) => {
        const created = await serverApiClient.workspace.create({
          body: {
            name: data.name,
            path: data.paths,
          }
        });
        await load();
        setSelected(created);
        props.onSelect?.(created);
      }}
    />
    </>
  );
}
