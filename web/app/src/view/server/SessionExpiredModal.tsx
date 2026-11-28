import {Show, createSignal, onCleanup} from "solid-js";
import {Dialog} from "@kobalte/core/dialog";

import {useLocaleContext} from "../../context/LocaleContext";
import {useServerContext} from "../../context/ServerContext";

/** 登录过期提示弹窗宿主。 */
export function SessionExpiredModal() {
  const server = useServerContext();

  return (
    <Show when={server.serverSessionExpired()}>
      <SessionExpiredDialog />
    </Show>
  );
}

function SessionExpiredDialog() {
  const {t} = useLocaleContext();
  const [seconds, setSeconds] = createSignal(3);

  const timer = window.setInterval(() => {
    setSeconds((current) => {
      if (current <= 1) {
        window.clearInterval(timer);
        window.location.reload();
        return 0;
      }
      return current - 1;
    });
  }, 1000);
  onCleanup(() => window.clearInterval(timer));

  return (
    <Dialog open modal>
      <Dialog.Portal>
        <Dialog.Overlay class="fixed inset-0 z-[90] bg-slate-950/50 backdrop-blur-sm" />
        <Dialog.Content
          class="fixed left-1/2 top-1/2 z-[90] w-[calc(100%-2rem)] max-w-sm -translate-x-1/2 -translate-y-1/2 rounded-xl border border-slate-200 bg-white p-5 shadow-xl outline-none dark:border-slate-700 dark:bg-slate-900"
          onPointerDownOutside={(event) => event.preventDefault()}
          onEscapeKeyDown={(event) => event.preventDefault()}
        >
          <Dialog.Title class="m-0 text-base font-semibold">
            {t("login.expiredTitle", "登录已过期")}
          </Dialog.Title>
          <Dialog.Description class="mt-2 text-[13px] leading-relaxed text-slate-500 dark:text-slate-400">
            {t("login.expired", "登录过期，请重新登录。")}
          </Dialog.Description>
          <p class="mt-4 text-[13px] font-medium text-slate-600 dark:text-slate-300">
            {t("login.expiredReload", "{seconds} 秒后刷新页面", {seconds: seconds()})}
          </p>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog>
  );
}
