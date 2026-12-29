/* The signed-in recruiter, shared by the shell and the screens. SessionProvider fills it from
   the auth client's session and GET /api/me; no session or a 401 means signed out, a 503
   auth_unavailable means the API can't check sign-in right now, and no answer or any other 5xx
   means the API or its database is down. */

import { createContext, useContext } from "react";

import type { Me } from "@/lib/api/endpoints";
import type { Rules } from "@/lib/rules";

export type SessionStatus = "loading" | "authed" | "anon" | "offline" | "unavailable";

export interface Session {
    status: SessionStatus;
    me: Me | null;
    /** Read the session and /api/me again. Resolves with the recruiter, or with null and the reason
      (null too when there is simply no session). */
    refresh: () => Promise<{ me: Me | null; error: unknown }>;
    /** Keep the shell in step after Settings saves the rules. */
    setRules: (rules: Rules) => void;
    /** Keep the shell in step after Pause everything or Resume. */
    setPaused: (pausedAt: string | null) => void;
    /** Ends the session and goes to `to` (sign-in by default). */
    signOut: (to?: string) => Promise<void>;
}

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
