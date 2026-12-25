import {type Accessor, createSignal, onCleanup, onSettled} from "solid-js";

import {type AuthSession, clearAuthSession, readAuthSession, saveAuthSession} from "../store/auth";
import {createSimpleContext} from "./ContextHelper";
import {clearChatStorage} from "../runtime/session/storage";
import {clearSessionTabs} from "../store/session-tabs";
import {clearSessionConfig} from "../store/session-config";
import {EVENT_NAMES, appEvents} from "../event-bus";
import {createRandomEntropy, sha256PureJs} from "../utils/message-digest";

async function hashUserToken(user: AuthSession["user"]): Promise<string> {
  const [r1, r2, r3] = createRandomEntropy(3);
  const payload = `${user.id}:${user.username}:${r1}:${r2}:${r3}`;
  const data = new TextEncoder().encode(payload);
  const subtle = globalThis.crypto?.subtle;

  if (subtle && typeof subtle.digest === "function") {
    const digest = await subtle.digest("SHA-256", data);
    return Array.from(new Uint8Array(digest))
      .map((byte) => byte.toString(16).padStart(2, "0"))
      .join("");
  }

  return sha256PureJs(data);
}

export interface LoginContextValue {
  ready: Accessor<boolean>;
  loginSession: Accessor<AuthSession | null>;
  loginUser: Accessor<AuthSession["user"] | null>;
  loginAuthenticated: Accessor<boolean>;
  clearSessionFunc: () => void;
  completeLoginFunc: (session: Omit<AuthSession, "user_token">) => Promise<void>;
  loginSessionExpired: () => void;
}

const loginCtx = createSimpleContext<LoginContextValue>({
  name: "LoginContext",
  gate: true,
  init: () => {
    const [loginSession, setLoginSession] = createSignal<AuthSession | null>(readAuthSession());
    const [ready, setReady] = createSignal(false);

    const completeLoginFunc = async (next: Omit<AuthSession, "user_token">) => {
      const userToken = await hashUserToken(next.user);
      const session = {...next, user_token: userToken};
      setLoginSession(session);
      saveAuthSession(session);
    };

    const clearSessionFunc = () => {
      clearChatStorage(window.localStorage);
      clearSessionTabs();
      clearSessionConfig();
      clearAuthSession();
      setLoginSession(null);
    };

    const offLogout = appEvents.on(
      EVENT_NAMES.auth.logout,
      () => clearSessionFunc(),
    );
    onCleanup(offLogout);

    const offExitClient = appEvents.on(
      EVENT_NAMES.auth.exitClient,
      () => clearSessionFunc(),
    );
    onCleanup(offExitClient);

    const loginAuthenticated = () => loginSession() !== null;

    const loginSessionExpired = () => {
      setLoginSession(null)
    }
    onSettled(() => {
       setReady(true)
    });

    return {
      ready,
      loginSession,
      loginUser: () => loginSession()?.user ?? null,
      loginAuthenticated,
      clearSessionFunc,
      completeLoginFunc,
      loginSessionExpired,
    };
  },
});

export const useLoginContext = loginCtx.use;
export const LoginProvider = loginCtx.provider;
