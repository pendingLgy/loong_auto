import {For, Show, createSignal, onCleanup} from "solid-js";
import type {ParentProps} from "solid-js";
import {useNavigate, useParams} from "@solidjs/router";

import {PanelIcon} from "../../assets/icons/PanelIcon";
import {useLayoutContext} from "../../context/LayoutContext";
import {SideNav} from "./side_nav/SideNav";
import {SideNavProvider} from "../../context/SideNavContext";
import {useServerContext} from "../../context/ServerContext";
import {EVENT_NAMES, workspaceEvents} from "../../event";
import type {SessionResponse} from "@loong/web-api";
import {useLocaleContext} from "../../context/LocaleContext";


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
  const {serverApiClient} = useServerContext();
  const {t} = useLocaleContext();
  const params = useParams<{conversationId?: string}>();
  const navigate = useNavigate();
  const [sessionItems, setSessionItems] = createSignal<SessionResponse[]>([]);
  const [sessionLoading, setSessionLoading] = createSignal(false);
  const [sessionError, setSessionError] = createSignal<string | null>(null);
  let sessionRequestId = 0;

  const loadSessions = async (workspaceId: string) => {
    const currentRequest = ++sessionRequestId;
    if (!workspaceId) {
      setSessionItems([]);
      setSessionLoading(false);
      setSessionError(null);
      return;
    }

    setSessionLoading(true);
    setSessionError(null);
    try {
      const result = await serverApiClient().session.list({
        workspace_id: workspaceId,
        page: 1,
        page_size: 100,
      });
      if (currentRequest === sessionRequestId) setSessionItems(result.rows ?? []);
    } catch (reason) {
      if (currentRequest === sessionRequestId) {
        setSessionItems([]);
        setSessionError(reason instanceof Error ? reason.message : String(reason));
      }
    } finally {
      if (currentRequest === sessionRequestId) setSessionLoading(false);
    }
  };

  const offWorkspace = workspaceEvents.on(EVENT_NAMES.workspace.selected, (event) => {
    void loadSessions(event.workspaceId);
  });
  onCleanup(() => {
    offWorkspace();
    sessionRequestId += 1;
  });

  const left_open = () => layoutSettings().left_open;
  const right_open = () => layoutSettings().right_open;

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
            <div class="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
              <button
                type="button"
                onClick={() => navigate("/")}
                class={`inline-flex h-8 shrink-0 items-center rounded-md px-3 text-[12px] outline-none transition focus-visible:ring-2 focus-visible:ring-indigo-500/40 ${
                  params.conversationId
                    ? "text-slate-500 hover:bg-slate-100 hover:text-slate-700 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                    : "bg-indigo-50 font-medium text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300"
                }`}
              >
                {t("chat.newConversation", "新对话")}
              </button>
              <For each={sessionItems()}>
                {(session) => {
                  const sessionId = () => session.session_id || session.id;
                  return (
                    <button
                      type="button"
                      onClick={() => navigate(`/chat/${sessionId()}`)}
                      title={session.session_title ?? sessionId()}
                      class={`inline-flex h-8 max-w-56 shrink-0 items-center rounded-md px-3 text-[12px] outline-none transition focus-visible:ring-2 focus-visible:ring-indigo-500/40 ${
                        params.conversationId === sessionId()
                          ? "bg-indigo-50 font-medium text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300"
                          : "text-slate-500 hover:bg-slate-100 hover:text-slate-700 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                      }`}
                    >
                      <span class="truncate">{session.session_title ?? sessionId()}</span>
                    </button>
                  );
                }}
              </For>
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
