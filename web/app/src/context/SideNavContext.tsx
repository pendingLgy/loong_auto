import {type Accessor, createSignal, type Setter,} from "solid-js";
import {createSimpleContext} from "./ContextHelper";


interface SideNavContextValue {
  serverOpen: Accessor<boolean>;
  setServerOpen: Setter<boolean>;
  localeOpen: Accessor<boolean>;
  setLocaleOpen: Setter<boolean>;
  exitConfirm: Accessor<boolean>;
  setExitConfirm: Setter<boolean>;
  settingsOpen: Accessor<boolean>;
  setSettingsOpen: Setter<boolean>;
  serverConfigOpen: Accessor<boolean>;
  setServerConfigOpen: Setter<boolean>;
}

const sideNavCtx = createSimpleContext<SideNavContextValue>({
  name: "SideNavContext",
  gate: true,
  init: () => {

    const [serverOpen, setServerOpen] = createSignal(false);
    const [localeOpen, setLocaleOpen] = createSignal(false);
    const [exitConfirm, setExitConfirm] = createSignal(false);
    const [settingsOpen, setSettingsOpen] = createSignal(false);
    const [serverConfigOpen, setServerConfigOpen] = createSignal(false);

    return {
      serverOpen,
      setServerOpen,
      localeOpen,
      setLocaleOpen,
      exitConfirm,
      setExitConfirm,
      settingsOpen,
      setSettingsOpen,
      serverConfigOpen,
      setServerConfigOpen,
    }

  },
})

export const useSideNavContext = sideNavCtx.use
export const SideNavProvider = sideNavCtx.provider
