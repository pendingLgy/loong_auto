import {ExitClientDialog} from "../../user/ExitClientDialog";
import {SideNavCenter} from "./SideNavCenter";
import {SideNavFooter} from "./SideNavFooter";
import {SideNavHeader} from "./SideNavHeader";
import {Accessor, Show} from "solid-js";
import {SettingsDialog} from "../../setting/SettingsDialog";
import {useSideNavContext} from "../../../context/SideNavContext";
import {ServerConfigDialog} from "../../server/ServerConfigDialog";
import {useServerContext} from "../../../context/ServerContext";


export interface SideNavProps {
  left_width: Accessor<any>,
  left_open: Accessor<boolean>,
}

/** 左侧导航：客户端信息、语言、主题、用户与设置入口。 */
export function SideNav(props: SideNavProps) {

  const left_width = props.left_width;
  const left_open = props.left_open;
  const {
    settingsOpen,
    setSettingsOpen,
    exitConfirm,
    setExitConfirm,
    serverConfigOpen,
    setServerConfigOpen,
  } = useSideNavContext()

  const server = useServerContext();

  const save = async (url: string, token: string) => {
    const ok = await server.saveAndConnectFunc(url, token);
    if (ok) setServerConfigOpen(false)
    return ok;
  };

  return (
    <>
      <aside
        aria-label="左侧导航"
        aria-hidden={left_open() ? "false" : "true"}
        style={{
          width: left_open() ? `${left_width()}px` : "0px",
          "min-width": left_open() ? "200px" : "0px",
        }}
        class={`${left_open() ? "max-lg:hidden lg:flex opacity-100" : "flex opacity-0 pointer-events-none"} shrink-0 flex-col overflow-hidden rounded-xl bg-white/70 shadow-sm transition-[width,min-width,opacity] duration-200 ease-out dark:bg-slate-900/60`}
      >
        <SideNavHeader/>
        <SideNavCenter/>
        <SideNavFooter/>
      </aside>

      <SettingsDialog
        open={settingsOpen}
        onOpenChange={setSettingsOpen}
      />

      <ExitClientDialog
        open={exitConfirm}
        onOpenChange={setExitConfirm}
      />

      <Show when={serverConfigOpen()}>
        <ServerConfigDialog
          checking={server.serverChecking}
          closable={server.serverConfigured}
          onClose={close}
          onTest={server.testConnectionFunc}
          onSave={save}
        />
      </Show>

    </>
  );
}
