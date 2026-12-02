/* The signed-in recruiter. The auth client (Neon Auth, or the dev adapter in tests) owns the
   session and hands out a JWT; every API call carries it as a bearer header, and GET /api/me
   turns it into the recruiter, creating the row on the first visit. */

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { getMe, type Me } from "@/lib/api/endpoints";
import { isAuthUnavailable, isUnreachable, setTokenSource, setUnauthorizedHandler } from "@/lib/api/http";
import { getAuth } from "@/lib/auth";
import { navigate, signInPath } from "@/lib/router";
import type { Rules } from "@/lib/rules";
import { cardStore } from "@/lib/cards";
import { resetSearches } from "@/lib/searches";
import { SessionContext, type Session, type SessionStatus } from "@/lib/session";

type Outcome = { me: Me } | { status: Exclude<SessionStatus, "loading" | "authed">; error: unknown };

async function load(): Promise<Outcome> {
  let token: string | null;
  try {
    token = await getAuth().getToken();
  } catch (error) {
    return { status: "anon", error };
  }
  if (!token) return { status: "anon", error: null };
  try {
    return { me: await getMe() };
  } catch (error) {
    // Only a refusal means signed out: the Neon session may still be good when the API can't
    // check it (auth_unavailable) or is down (no answer, any other 5xx), and sending the
    // recruiter to sign in again then would only fail. A 401, or anything unexpected, counts as
    // signed out, so the page never hangs on a loader.
    if (isAuthUnavailable(error)) return { status: "unavailable", error };
    return { status: isUnreachable(error) ? "offline" : "anon", error };
  }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<SessionStatus>("loading");
  const [me, setMe] = useState<Me | null>(null);
  const statusRef = useRef(status);

  useEffect(() => {
    statusRef.current = status;
  }, [status]);

  const apply = useCallback((outcome: Outcome) => {
    if ("me" in outcome) {
      setMe(outcome.me);
      setStatus("authed");
      return { me: outcome.me, error: null };
    }
    setMe(null);
    setStatus(outcome.status);
    return { me: null, error: outcome.error };
  }, []);

  const refresh = useCallback(() => load().then(apply), [apply]);

  const end = useCallback(async (to: string) => {
    try {
      await getAuth().signOut();
    } catch {
      // The local session is cleared either way.
    }
    resetSearches();
    cardStore.reset();
    setMe(null);
    setStatus("anon");
    navigate(to, { replace: true });
  }, []);

  useEffect(() => {
    const unsetToken = setTokenSource(() => getAuth().getToken());
    // A 401 on a request that carried a token: the session ended under us. Back to sign in,
    // remembering the page.
    const unsetHandler = setUnauthorizedHandler(() => {
      if (statusRef.current !== "authed") return;
      end(signInPath(window.location.pathname + window.location.search)).catch(() => undefined);
    });
    let live = true;
    load().then((outcome) => live && apply(outcome)).catch(() => undefined);
    return () => {
      live = false;
      unsetHandler();
      unsetToken();
    };
  }, [apply, end]);

  const setRules = useCallback((rules: Rules) => {
    setMe((current) => (current ? { ...current, rules } : current));
  }, []);

  const setPaused = useCallback((pausedAt: string | null) => {
    setMe((current) => (current ? { ...current, user: { ...current.user, paused_at: pausedAt } } : current));
  }, []);

  const signOut = useCallback(() => end("/signin"), [end]);

  const value = useMemo<Session>(
    () => ({ status, me, refresh, setRules, setPaused, signOut }),
    [status, me, refresh, setRules, setPaused, signOut],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}
