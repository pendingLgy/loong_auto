import {For, Show, createEffect, createSignal, onCleanup} from "solid-js";

import {ChevronLeftIcon} from "../../../assets/icons/ChevronLeftIcon";
import {ChevronRightIcon} from "../../../assets/icons/ChevronRightIcon";
import {CloseIcon} from "../../../assets/icons/CloseIcon";
import {PluginIcon} from "../../../assets/icons/PluginIcon";
import {PlusIcon} from "../../../assets/icons/PlusIcon";
import {useLocaleContext} from "../../../context/LocaleContext";
import {DirectoryBrowserPage} from "../../plugins/file/DirectoryBrowserPage";
import {FileContentBrowser} from "../../plugins/file/FileContentBrowser";
import {WebAutoPluginPage} from "../../plugins/web-auto/WebAutoPluginPage";
import {PLUGINS} from "../../plugins";
import {PluginPanel} from "./PluginPanel";
import {useRightPanelContext} from "../../../context/RightPanelContext";

export interface RightPanelProps {
  open: boolean;
}

const WebAutoPluginIcon = PLUGINS.find((plugin) => plugin.key === "web-auto")?.icon ?? PluginIcon;
const WorkspaceDirectoryIcon = PLUGINS.find((plugin) => plugin.key === "workspace-directory")?.icon ?? PluginIcon;

/** 右侧栏：头部为打开的文件标签，内容为目录/文件浏览。 */
export function RightPanel(props: RightPanelProps) {
  const {t} = useLocaleContext();
  const {
    openFiles,
    activeFile,
    openWorkspacePlugins,
    openWebAutoPlugins,
    activeWorkspaceId,
    pluginsOpen,
    activePlugin,
    pluginWorkspace,
    selectWebAutoFunc,
    closeWebAutoFunc,
    selectFileFunc,
    selectWorkspaceFunc,
    showPluginsFunc,
    closeFileFunc,
    closeWorkspaceFunc,
  } = useRightPanelContext();
  const [tabsRef, setTabsRef] = createSignal<HTMLDivElement>();
  const [canScrollLeft, setCanScrollLeft] = createSignal(false);
  const [canScrollRight, setCanScrollRight] = createSignal(false);
  let resizeObserver: ResizeObserver | undefined;

  const updateScrollButtons = () => {
    const element = tabsRef();
    if (!element) {
      setCanScrollLeft(false);
      setCanScrollRight(false);
      return;
    }
    setCanScrollLeft(element.scrollLeft > 1);
    setCanScrollRight(
      element.scrollLeft + element.clientWidth < element.scrollWidth - 1,
    );
  };

  const bindTabsRef = (element: HTMLDivElement) => {
    setTabsRef(element);
    resizeObserver?.disconnect();
    resizeObserver = new ResizeObserver(updateScrollButtons);
    resizeObserver.observe(element);
    requestAnimationFrame(updateScrollButtons);
  };

  const scrollTabs = (direction: -1 | 1) => {
    const element = tabsRef();
    if (!element) return;
    element.scrollBy({
      left: direction * Math.max(120, element.clientWidth * 0.6),
      behavior: "smooth",
    });
  };

  createEffect(
    () => ({files: openFiles(), active: activeFile()?.path}),
    () => {
      requestAnimationFrame(updateScrollButtons);
    },
  );

  createEffect(
    () => ({
      path: activeFile()?.path,
      workspaceId: !pluginsOpen() && !activeFile() ? activeWorkspaceId() : null,
      element: tabsRef(),
    }),
    ({path, workspaceId, element}) => {
      if (!element) return;
      if (!path && !workspaceId) {
        element.scrollTo({left: 0, behavior: "smooth"});
        return;
      }
      requestAnimationFrame(() => {
        const selector = path
          ? `[data-file-path="${CSS.escape(path)}"]`
          : `[data-workspace-id="${CSS.escape(workspaceId ?? "")}"]`;
        const target = element.querySelector<HTMLElement>(selector);
        if (!target) return;
        const targetRect = target.getBoundingClientRect();
        const containerRect = element.getBoundingClientRect();
        const targetLeft = element.scrollLeft
          + targetRect.left
          - containerRect.left;
        const left = targetLeft
          - (element.clientWidth - targetRect.width) / 2;
        element.scrollTo({
          left: Math.max(0, left),
          behavior: "smooth",
        });
      });
    },
  );

  onCleanup(() => resizeObserver?.disconnect());

  return (
    <>
      <Show when={openWorkspacePlugins().length > 0 || openWebAutoPlugins().length > 0 || openFiles().length > 0}>
      <header
        class="flex h-14 min-w-[240px] shrink-0 items-center border-b border-slate-200 px-2 shadow-sm dark:border-slate-800"
      >
        <button
          type="button"
          onClick={showPluginsFunc}
          aria-pressed={pluginsOpen() ? "true" : "false"}
          aria-label={t("files.plugin.open", "打开插件")}
          title={t("files.plugin.open", "打开插件")}
          class="grid h-7 w-7 shrink-0 place-items-center rounded-md text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-200"
        >
          <PlusIcon class="h-3.5 w-3.5"/>
        </button>

        <Show when={canScrollLeft() || canScrollRight()}>
          <button
            type="button"
            aria-label={t("files.page.scrollLeft", "向左滚动文件标签")}
            disabled={!canScrollLeft()}
            onClick={() => scrollTabs(-1)}
            class="grid h-7 w-7 shrink-0 place-items-center rounded-full text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 disabled:cursor-default disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-slate-400 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-200 dark:disabled:hover:bg-transparent dark:disabled:hover:text-slate-500"
          >
            <ChevronLeftIcon class="h-4 w-4"/>
          </button>
        </Show>

        <div
          ref={bindTabsRef}
          onScroll={updateScrollButtons}
          role="tablist"
          aria-label={t("files.page.files", "已打开标签")}
          class="no-scrollbar relative flex min-w-0 flex-1 items-center gap-1 overflow-x-auto py-2"
        >
          <For each={openWorkspacePlugins()}>
            {(workspace) => {
              const active = () => !pluginsOpen()
                && !activeFile()
                && activeWorkspaceId() === workspace.id;
              return (
                <span
                  data-workspace-id={workspace.id}
                  class={`inline-flex shrink-0 items-center rounded-md ${
                    active()
                      ? "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300"
                      : "text-slate-500 dark:text-slate-400"
                  }`}
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={active() ? "true" : "false"}
                    title={workspace.path[0] ?? workspace.name ?? workspace.id}
                    onClick={() => selectWorkspaceFunc(workspace.id)}
                    class="inline-flex max-w-[140px] items-center gap-1 rounded-l-md px-2 py-1 text-[11px] outline-none hover:bg-slate-100 dark:hover:bg-slate-800"
                  >
                    <WorkspaceDirectoryIcon class="h-3 w-3 shrink-0"/>
                    <span class="truncate">
                      {workspace.name?.trim() || workspace.path[0] || t("files.page.directory", "目录")}
                    </span>
                  </button>
                  <button
                    type="button"
                    aria-label={t("files.page.closeWorkspace", "关闭工作区")}
                    title={t("files.page.closeWorkspace", "关闭工作区")}
                    onClick={() => closeWorkspaceFunc(workspace.id)}
                    class="grid h-6 w-5 place-items-center rounded-r-md text-slate-400 outline-none hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                  >
                    <CloseIcon class="h-3 w-3"/>
                  </button>
                </span>
              );
            }}
          </For>

          <For each={openWebAutoPlugins()}>
            {(workspace) => {
              const active = () => activePlugin() === "web-auto" && pluginWorkspace()?.id === workspace.id;
              return (
                <span
                  data-web-auto-workspace-id={workspace.id}
                  class={`inline-flex shrink-0 items-center rounded-md ${
                    active()
                      ? "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300"
                      : "text-slate-500 dark:text-slate-400"
                  }`}
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={active() ? "true" : "false"}
                    title={`${t("webAuto.title", "Web 自动化流程")} · ${workspace.name ?? workspace.path[0] ?? workspace.id}`}
                    onClick={() => selectWebAutoFunc(workspace.id)}
                    class="inline-flex max-w-[150px] items-center gap-1 rounded-l-md px-2 py-1 text-[11px] outline-none hover:bg-slate-100 dark:hover:bg-slate-800"
                  >
                    <WebAutoPluginIcon class="h-3 w-3 shrink-0"/>
                    <span class="truncate">
                      {workspace.name?.trim() || workspace.path[0] || workspace.id}
                    </span>
                  </button>
                  <button
                    type="button"
                    aria-label={t("webAuto.closeTab", "关闭自动化标签")}
                    title={t("webAuto.closeTab", "关闭自动化标签")}
                    onClick={() => closeWebAutoFunc(workspace.id)}
                    class="grid h-6 w-5 place-items-center rounded-r-md text-slate-400 outline-none hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                  >
                    <CloseIcon class="h-3 w-3"/>
                  </button>
                </span>
              );
            }}
          </For>

          <For each={openFiles()}>
            {(file) => (
              <span
                data-file-path={file.path}
                class={`inline-flex shrink-0 items-center rounded-md ${
                  !pluginsOpen() && activeFile()?.path === file.path
                    ? "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300"
                    : "text-slate-500 dark:text-slate-400"
                }`}
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={!pluginsOpen() && activeFile()?.path === file.path ? "true" : "false"}
                  title={file.path}
                  onClick={() => selectFileFunc(file.path)}
                  class="max-w-[120px] truncate rounded-l-md px-2 py-1 text-[11px] outline-none hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  {file.name}
                </button>
                <button
                  type="button"
                  aria-label={t("files.page.closeFile", "关闭文件")}
                  title={t("files.page.closeFile", "关闭文件")}
                  onClick={() => closeFileFunc(file.path)}
                  class="grid h-6 w-5 place-items-center rounded-r-md text-slate-400 outline-none hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                >
                  <CloseIcon class="h-3 w-3"/>
                </button>
              </span>
            )}
          </For>
        </div>

        <Show when={canScrollLeft() || canScrollRight()}>
          <button
            type="button"
            aria-label={t("files.page.scrollRight", "向右滚动文件标签")}
            disabled={!canScrollRight()}
            onClick={() => scrollTabs(1)}
            class="grid h-7 w-7 shrink-0 place-items-center rounded-full text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 disabled:cursor-default disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-slate-400 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-200 dark:disabled:hover:bg-transparent dark:disabled:hover:text-slate-500"
          >
            <ChevronRightIcon class="h-4 w-4"/>
          </button>
        </Show>
      </header>
      </Show>

      <Show when={props.open}>
        <Show when={pluginsOpen() || (!activePlugin() && openWorkspacePlugins().length === 0 && !activeFile())}>
          <PluginPanel/>
        </Show>
        <For each={openWebAutoPlugins()}>
          {(workspace) => (
            <div class={`${
              activePlugin() === "web-auto" && pluginWorkspace()?.id === workspace.id
                ? "flex"
                : "hidden"
            } min-h-0 flex-1 flex-col`}>
              <WebAutoPluginPage workspace={workspace}/>
            </div>
          )}
        </For>
        <For each={openWorkspacePlugins()}>
          {(workspace) => (
            <div class={`${
              !pluginsOpen() && !activeFile() && activeWorkspaceId() === workspace.id
                ? "flex"
                : "hidden"
            } min-h-0 flex-1 flex-col`}>
              <DirectoryBrowserPage workspace={workspace}/>
            </div>
          )}
        </For>
        <Show when={!pluginsOpen() && activeFile()}>
          {(file) => <FileContentBrowser file={file()}/>}
        </Show>
      </Show>
    </>
  );
}
