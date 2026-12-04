import {createEffect, createMemo, createSignal, For, onCleanup, onSettled, Show} from "solid-js";
import type {ParentProps} from "solid-js";
import type {SessionResponse, WorkspaceResponse} from "@loong/web-api";
import {useNavigate, useParams} from "@solidjs/router";

import {PanelIcon} from "../../assets/icons/PanelIcon";
import {ChevronLeftIcon} from "../../assets/icons/ChevronLeftIcon";
import {ChevronRightIcon} from "../../assets/icons/ChevronRightIcon";
import {PinIcon} from "../../assets/icons/PinIcon";
import {PinOffIcon} from "../../assets/icons/PinOffIcon";
import {CloseIcon} from "../../assets/icons/CloseIcon";
import {useLayoutContext} from "../../context/LayoutContext";
import {SideNav} from "./side_nav/SideNav";
import {SideNavProvider} from "../../context/SideNavContext";
import {useLocaleContext} from "../../context/LocaleContext";
import {useSessionContext} from "../../context/SessionContext";
import {useServerContext} from "../../context/ServerContext";


function LeftDropView() {

  const {startResizeFunc} = useLayoutContext();

  return (
    <>
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="调整左侧导航宽度"
        onPointerDown={(event) => startResizeFunc("left", event)}
        class="group flex w-2.5 shrink-0 cursor-col-resize items-center justify-center max-lg:hidden"
      >
        <span
          class="h-10 w-0.5 rounded-full bg-slate-300 transition-colors group-hover:bg-indigo-400 dark:bg-slate-700"/>
      </div>
    </>
  )
}

function RightDropView() {
  const {startResizeFunc} = useLayoutContext();

  return (
    <>
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="调整右侧详情宽度"
        onPointerDown={(event) => startResizeFunc("right", event)}
        class="group flex w-2.5 shrink-0 cursor-col-resize items-center justify-center max-lg:hidden"
      >
        <span
          class="h-10 w-0.5 rounded-full bg-slate-300 transition-colors group-hover:bg-indigo-400 dark:bg-slate-700"/>
      </div>
    </>
  )
}

function MainPanel(props: ParentProps) {
  const {layoutSettings, setLeftOpenFunc, setRightOpenFunc} = useLayoutContext();
  const {sessionItems, sessionTabs, sessionPinnedIds, sessionOpenFunc, sessionCloseFunc, sessionPinToggleFunc, sessionLoading, sessionError} = useSessionContext();
  const {serverApiClient} = useServerContext();
  const {t} = useLocaleContext();
  const [workspaces, setWorkspaces] = createSignal<WorkspaceResponse[]>([]);
  const params = useParams<{conversationId?: string}>();
  const navigate = useNavigate();
  const left_open = () => layoutSettings().left_open;
  const right_open = () => layoutSettings().right_open;
  let tabsRef: HTMLDivElement | undefined;
  let tabsObserver: ResizeObserver | undefined;
  let pinnedRef: HTMLDivElement | undefined;
  const [canScrollLeft, setCanScrollLeft] = createSignal(false);
  const [canScrollRight, setCanScrollRight] = createSignal(false);

  const updateScrollButtons = () => {
    if (!tabsRef) {
      setCanScrollLeft(false);
      setCanScrollRight(false);
      return;
    }
    setCanScrollLeft(tabsRef.scrollLeft > 1);
    setCanScrollRight(
      tabsRef.scrollLeft + tabsRef.clientWidth < tabsRef.scrollWidth - 1,
    );
  };

  const bindTabsRef = (element: HTMLDivElement) => {
    tabsRef = element;
    tabsObserver?.disconnect();
    tabsObserver = new ResizeObserver(updateScrollButtons);
    tabsObserver.observe(element);
    requestAnimationFrame(updateScrollButtons);
  };

  onCleanup(() => tabsObserver?.disconnect());

  const scrollTabs = (direction: -1 | 1) => {
    if (!tabsRef) return;
    tabsRef.scrollBy({
      left: direction * Math.max(160, tabsRef.clientWidth * 0.6),
      behavior: "smooth",
    });
  };

  const removeTab = (sessionId: string) => {
    const remaining = sessionTabs().filter((tab) =>
      (tab.session_id || tab.id) !== sessionId);

    sessionCloseFunc(sessionId);

    if (params.conversationId === sessionId) {
      const next = remaining[0];
      navigate(next ? `/chat/${next.session_id || next.id}` : "/");
    }
  };

  const workspaceLabel = (workspaceId: string | null) => {
    if (!workspaceId) return t("workspace.title", "工作区");
    const workspace = workspaces().find((item) => item.id === workspaceId);
    return workspace?.name?.trim() || workspace?.path[0] || workspaceId;
  };

  const pinnedTabItems = createMemo(() => sessionTabs().filter((tab) =>
    sessionPinnedIds().has(tab.session_id || tab.id)));
  const unpinnedTabItems = createMemo(() => sessionTabs().filter((tab) =>
    !sessionPinnedIds().has(tab.session_id || tab.id)));

  const renderTab = (session: SessionResponse) => {
    const sessionId = () => session.session_id || session.id;
    const active = () => params.conversationId === sessionId();
    const pinned = () => sessionPinnedIds().has(sessionId());
    const tabTitle = () =>
      `${workspaceLabel(session.workspace_id)}/${session.session_title?.trim() || sessionId()}`;
    const tabLabel = () =>
      session.session_title?.trim() || sessionId();

    return (
      <div
        data-session-id={sessionId()}
        class={`group relative flex h-8 max-w-56 shrink-0 items-center rounded-full border transition ${
          active()
            ? "border-indigo-200 bg-indigo-50 text-indigo-600 dark:border-indigo-500/30 dark:bg-indigo-500/10 dark:text-indigo-300"
            : "border-slate-200 bg-slate-50 text-slate-500 hover:border-slate-300 hover:bg-slate-100 hover:text-slate-700 dark:border-slate-700 dark:bg-slate-800/60 dark:text-slate-400 dark:hover:border-slate-600 dark:hover:bg-slate-800 dark:hover:text-slate-200"
        }`}
      >
        <button
          type="button"
          role="tab"
          aria-selected={active() ? "true" : "false"}
          onClick={() => navigate(`/chat/${sessionId()}`)}
          title={tabTitle()}
          class={`inline-flex h-full min-w-0 flex-1 items-center rounded-full py-0 pl-3 text-[12px] outline-none transition-[padding] focus-visible:ring-2 focus-visible:ring-indigo-500/40 ${
            active()
              ? "pr-14"
              : "pr-3 group-hover:pr-15 group-focus-within:pr-15"
          } ${active() ? "font-medium" : ""}`}
        >
          <span class="truncate">{tabLabel()}</span>
        </button>

        <span
          class={`pointer-events-none absolute right-1 top-1/2 z-10 flex -translate-y-1/2 items-center gap-0.5 rounded-full bg-inherit pl-1 transition-opacity ${
            active()
              ? "opacity-100"
              : "opacity-0 group-hover:opacity-100 group-focus-within:opacity-100"
          }`}
        >
          <button
            type="button"
            aria-label={pinned() ? "取消固定会话" : "固定会话"}
            aria-pressed={pinned() ? "true" : "false"}
            title={pinned() ? "取消固定" : "固定"}
            onClick={() => sessionPinToggleFunc(sessionId())}
            class={`pointer-events-auto grid h-6 w-6 place-items-center rounded-full outline-none transition hover:bg-black/5 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:hover:bg-white/10 ${active() ? "text-indigo-600 dark:text-indigo-300" : "text-slate-400 dark:text-slate-500"}`}
          >
            <Show when={pinned()} fallback={<PinIcon class="h-3.5 w-3.5" />}>
              <PinOffIcon class="h-3.5 w-3.5" />
            </Show>
          </button>
          <button
            type="button"
            aria-label="移除会话标签"
            title="移除"
            onClick={() => removeTab(sessionId())}
            class="pointer-events-auto grid h-6 w-6 place-items-center rounded-full text-slate-400 outline-none transition hover:bg-black/5 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-500 dark:hover:bg-white/10 dark:hover:text-slate-200"
          >
            <CloseIcon class="h-3.5 w-3.5" />
          </button>
        </span>
      </div>
    );
  };

  createEffect(
    () => ({tabs: sessionTabs(), pinned: sessionPinnedIds()}),
    () => {
      requestAnimationFrame(updateScrollButtons);
    },
  );

  createEffect(
    () => ({
      conversationId: params.conversationId,
      tabs: sessionTabs(),
      pinned: sessionPinnedIds(),
    }),
    ({conversationId}) => {
      if (!conversationId) return;

      requestAnimationFrame(() => {
        const selected = `[data-session-id="${CSS.escape(conversationId)}"]`;
        const container = pinnedRef?.querySelector<HTMLElement>(selected)
          ? pinnedRef
          : tabsRef;
        if (!container) return;

        const active = container.querySelector<HTMLElement>(selected);
        if (!active) return;

        const left = active.offsetLeft
          - (container.clientWidth - active.offsetWidth) / 2;
        container.scrollTo({
          left: Math.max(0, left),
          behavior: "smooth",
        });
      });
    },
  );

  createEffect(
    () => ({conversationId: params.conversationId, items: sessionItems()}),
    ({conversationId, items}) => {
      if (!conversationId) return;
      const session = items.find((item) =>
        (item.session_id || item.id) === conversationId);
      if (session) sessionOpenFunc(session);
    },
  );

  onSettled(() => {
    void serverApiClient().workspace.list({page: 1, page_size: 100})
      .then((result) => setWorkspaces(result.rows ?? []))
      .catch(() => setWorkspaces([]));
  });

  return (
    <>
      <main
        class="flex min-w-[480px] flex-1 flex-col overflow-hidden rounded-xl bg-white/70 shadow-sm dark:bg-slate-900/60">
        <header
          class="flex h-14 shrink-0 items-center justify-between gap-4 border-b border-slate-200 bg-white/90 px-4 shadow-sm backdrop-blur dark:border-slate-800 dark:bg-slate-900/90">
          <div class="flex min-w-0 flex-1 items-center gap-2">
            <button
              type="button"
              onClick={() => setLeftOpenFunc(!left_open())}
              aria-label={left_open() ? "收起左侧区域" : "展开左侧区域"}
              aria-pressed={left_open() ? "true" : "false"}
              title={left_open() ? "收起左侧区域" : "展开左侧区域"}
              class="grid h-8 w-8 shrink-0 place-items-center rounded-md text-slate-500 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            >
              <PanelIcon expanded={left_open()} class="h-4 w-4"/>
            </button>
            <div class="flex min-w-0 flex-1 items-center gap-1">
              <Show when={pinnedTabItems().length > 0}>
                <div
                  ref={(element) => { pinnedRef = element; }}
                  class="no-scrollbar flex max-w-[35%] shrink-0 items-center gap-1.5 overflow-x-auto overflow-y-hidden"
                >
                  <For each={pinnedTabItems()}>
                    {(session) => renderTab(session)}
                  </For>
                </div>
                <span class="h-5 w-px shrink-0 bg-slate-200 dark:bg-slate-700" />
              </Show>

              <button
                type="button"
                aria-label="向左滚动会话标签"
                disabled={!canScrollLeft()}
                onClick={() => scrollTabs(-1)}
                class="grid h-7 w-7 shrink-0 place-items-center rounded-full text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 disabled:cursor-default disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-slate-400 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-200 dark:disabled:hover:bg-transparent dark:disabled:hover:text-slate-500"
              >
                <ChevronLeftIcon class="h-4 w-4" />
              </button>

              <div
                ref={bindTabsRef}
                onScroll={updateScrollButtons}
                role="tablist"
                aria-label={t("chat.conversationTitle", "对话标签")}
                class="no-scrollbar relative flex min-w-0 flex-1 items-center gap-1.5 overflow-x-auto overflow-y-hidden py-2"
              >
                <For each={unpinnedTabItems()}>
                  {(session) => renderTab(session)}
                </For>
              </div>

              <button
                type="button"
                aria-label="向右滚动会话标签"
                disabled={!canScrollRight()}
                onClick={() => scrollTabs(1)}
                class="grid h-7 w-7 shrink-0 place-items-center rounded-full text-slate-400 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 disabled:cursor-default disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-slate-400 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-slate-200 dark:disabled:hover:bg-transparent dark:disabled:hover:text-slate-500"
              >
                <ChevronRightIcon class="h-4 w-4" />
              </button>
            </div>

            <Show when={sessionLoading()}>
                <span class="shrink-0 px-2 text-[11px] text-slate-400 dark:text-slate-500">
                  {t("common.loading", "加载中…")}
                </span>
              </Show>
              <Show when={sessionError()}>
                <span role="alert" class="shrink-0 px-2 text-[11px] text-red-600 dark:text-red-400">
                  {sessionError()}
                </span>
              </Show>
          </div>

          <button
            type="button"
            onClick={() => setRightOpenFunc(!right_open())}
            aria-label={right_open() ? "收起右侧区域" : "展开右侧区域"}
            aria-pressed={right_open() ? "true" : "false"}
            title={right_open() ? "收起右侧区域" : "展开右侧区域"}
            class="grid h-8 w-8 shrink-0 place-items-center rounded-md text-slate-500 outline-none transition hover:bg-slate-100 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
          >
            <PanelIcon expanded={!right_open()} class="h-4 w-4"/>
          </button>
        </header>

        <div class="min-h-0 flex-1 overflow-hidden">
          {props.children}
        </div>
      </main>
    </>
  )
}

/** 主页面左、中、右三栏布局，支持拖动与折叠。 */
export function MainLayout(props: ParentProps) {

  const {layoutSettings} = useLayoutContext();

  const left_open = () => layoutSettings().left_open;
  const left_width = () => layoutSettings().left_width;
  const right_width = () => layoutSettings().right_width;
  const right_open = () => layoutSettings().right_open;

  return (
    <>
      <div
        class="flex h-dvh w-full min-h-0 gap-0 overflow-hidden bg-slate-50 p-2.5 text-slate-900 dark:bg-slate-950 dark:text-slate-100">

        <SideNavProvider>
          <SideNav left_open={left_open} left_width={left_width}/>
        </SideNavProvider>

        <Show when={left_open()}>

          <LeftDropView/>
        </Show>

        <MainPanel>{props.children}</MainPanel>

        <Show when={right_open()}>
          <RightDropView/>
        </Show>

        <aside
            aria-label="右侧详情"
            aria-hidden={right_open() ? "false" : "true"}
            style={{
              width: right_open() ? `${right_width()}px` : "0px",
              "min-width": right_open() ? "240px" : "0px",
            }}
            class={`${right_open() ? "max-lg:hidden lg:flex opacity-100" : "flex opacity-0 pointer-events-none"} shrink-0 flex-col overflow-hidden rounded-xl bg-white/70 shadow-sm transition-[width,min-width,opacity] duration-200 ease-out dark:bg-slate-900/60`}
          >
            <header
              class="flex h-14 min-w-[240px] shrink-0 items-center justify-between gap-3 border-b border-slate-200 px-4 shadow-sm dark:border-slate-800">
              <div class="min-w-0 truncate text-sm font-semibold">
                {"详情"}
              </div>
            </header>
            <div class="flex min-h-0 min-w-[240px] flex-1 flex-col gap-3 overflow-auto p-4"/>
          </aside>

      </div>

    </>
  );
}
