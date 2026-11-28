import {LayoutProvider} from "../context/LayoutContext";
import {LoginProvider} from "../context/LoginContext";
import {SessionProvider} from "../context/SessionContext";
import {ServerProvider} from "../context/ServerContext";
import {Router} from "./session/router";
import {ShowLoginDialog} from "./login/LoginDialog";
import {ServerConfig} from "./server/ServerConfig";

/** Web 首页视图。 */
export function IndexView() {
  return (
    <ServerProvider>
      <ServerConfig>
        <LoginProvider>
          <ShowLoginDialog>
            <LayoutProvider>
              <SessionProvider>
                <Router/>
              </SessionProvider>
            </LayoutProvider>
          </ShowLoginDialog>
        </LoginProvider>
      </ServerConfig>
    </ServerProvider>
  );
}
