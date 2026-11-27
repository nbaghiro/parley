/* The signed-in recruiter, shared by the shell and the screens. SessionProvider fills it from
   GET /api/me; a 401 means signed out, and a network or proxy error means the API is down. */

import { createContext, useContext } from "react";

import type { Me } from "@/lib/api/endpoints";
import type { Rules } from "@/lib/rules";

export type SessionStatus = "loading" | "authed" | "anon" | "offline";

export type Session = {
  status: SessionStatus;
  me: Me | null;
  /** Re-read /api/me. Resolves with the recruiter, or null when signed out or unreachable. */
  refresh: () => Promise<Me | null>;
  /** Keep the shell in step after Settings saves the rules. */
  setRules: (rules: Rules) => void;
  signOut: () => Promise<void>;
};

export const SessionContext = createContext<Session | null>(null);

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession must be used inside <SessionProvider>.");
  return session;
}

/** For screens that only render inside the signed-in shell. */
export function useMe(): Me {
  const { me } = useSession();
  if (!me) throw new Error("useMe needs a signed-in recruiter.");
  return me;
}
