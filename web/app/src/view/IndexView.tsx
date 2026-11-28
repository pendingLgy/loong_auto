import {LayoutProvider} from "../context/LayoutContext";
import {LoginProvider} from "../context/LoginContext";
import {ServerProvider} from "../context/ServerContext";
import {SessionExpiredModal} from "./server/SessionExpiredModal";
import {MainLayout} from "./layout/MainLayout";
import {ShowLoginDialog} from "./login/LoginDialog";
import {ServerConfigModal} from "./server/ServerConfigDialog";

/** Web 首页视图。 */
export function IndexView() {
  return (
    <ServerProvider>
      <ServerConfigModal/>
      <SessionExpiredModal/>
      <LoginProvider>
        <ShowLoginDialog />
        <LayoutProvider>
          <MainLayout/>
        </LayoutProvider>
      </LoginProvider>
    </ServerProvider>
  );
}
