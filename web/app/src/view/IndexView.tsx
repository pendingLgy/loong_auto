import {LayoutProvider} from "../context/LayoutContext";
import {LoginProvider} from "../context/LoginContext";
import {SessionProvider} from "../context/SessionContext";
import {SessionConnectionTips} from "./session/SessionConnectionTips";
import {ServerProvider} from "../context/ServerContext";
import {Router} from "./session/router";
import {ShowLoginDialog} from "./login/LoginDialog";
import {ServerConfig} from "./server/ServerConfig";
import {ChatProvider} from "../context/ChatContext";

/** Web 首页视图。 */
export function IndexView() {
  return (
    <ServerProvider>
      <ServerConfig>
        <LoginProvider>
          <ShowLoginDialog>
            <LayoutProvider>
              <ChatProvider>
                <SessionProvider>
                  <Router/>
                </SessionProvider>
                <SessionConnectionTips/>
              </ChatProvider>
            </LayoutProvider>
          </ShowLoginDialog>
        </LoginProvider>
      </ServerConfig>
    </ServerProvider>
  );
}
