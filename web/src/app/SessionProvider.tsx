import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { getMe, logout, type Me } from "@/lib/api/endpoints";
import { isUnauthorized, isUnreachable } from "@/lib/api/http";
import { navigate } from "@/lib/router";
import type { Rules } from "@/lib/rules";
import { resetSearches } from "@/lib/searches";
import { SessionContext, type Session, type SessionStatus } from "@/lib/session";

/** A 401 is a signed-out visitor. No answer or a proxy error means the API isn't running.
    Anything else also counts as signed out, so the page never hangs on a loader. */
function statusForError(error: unknown): SessionStatus {
  return isUnreachable(error) && !isUnauthorized(error) ? "offline" : "anon";
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<SessionStatus>("loading");
  const [me, setMe] = useState<Me | null>(null);

  const apply = useCallback((outcome: { me: Me } | { error: unknown }) => {
    if ("me" in outcome) {
      setMe(outcome.me);
      setStatus("authed");
      return outcome.me;
    }
    setMe(null);
    setStatus(statusForError(outcome.error));
    return null;
  }, []);

  const refresh = useCallback(
    () => getMe().then((me) => apply({ me }), (error: unknown) => apply({ error })),
    [apply],
  );

  useEffect(() => {
    let live = true;
    getMe().then(
      (me) => live && apply({ me }),
      (error: unknown) => live && apply({ error }),
    );
    return () => {
      live = false;
    };
  }, [apply]);

  const setRules = useCallback((rules: Rules) => {
    setMe((current) => (current ? { ...current, rules } : current));
  }, []);

  const signOut = useCallback(async () => {
    try {
      await logout();
    } catch {
      // The cookie is cleared server-side when the call lands; either way we leave the app.
    }
    resetSearches();
    setMe(null);
    setStatus("anon");
    navigate("/signin", { replace: true });
  }, []);

  const value = useMemo<Session>(
    () => ({ status, me, refresh, setRules, signOut }),
    [status, me, refresh, setRules, signOut],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}
