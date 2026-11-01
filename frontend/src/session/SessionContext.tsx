// The demo session (FR-AUTH-05): the token lives in React state only, never in localStorage, sessionStorage,
// cookies, or URLs. A reload returns to login. A 401 from any call ends the session.

import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

import { makeApi, type Api } from "../api/endpoints";
import type { Session } from "../api/types";

interface SessionValue {
  session: Session | null;
  api: Api;
  signIn: (session: Session) => void;
  signOut: () => void;
}

const SessionContext = createContext<SessionValue | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const value = useMemo<SessionValue>(
    () => ({
      session,
      api: makeApi({ token: session?.token ?? null, onUnauthorized: () => setSession(null) }),
      signIn: setSession,
      signOut: () => setSession(null),
    }),
    [session],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession must be used inside SessionProvider");
  return value;
}
