/* The signed-in recruiter. The auth client says whether there is a session: in production the
   API's `parley_session` cookie, which every API call carries on its own; with the dev adapter a
   bearer token the API client adds. GET /api/me then turns the session into the recruiter,
   creating the row on the first visit. */

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { getMe, type Me } from "@/lib/api/endpoints";
import {
    isAuthUnavailable,
    isUnauthorized,
    isUnreachable,
    setTokenSource,
    setUnauthorizedHandler,
} from "@/lib/api/http";
import { getAuth } from "@/lib/auth/client";
import { navigate, signInPath } from "@/lib/router";
import type { Rules } from "@/lib/rules";
import { cardStore } from "@/lib/cards";
import { resetSearches } from "@/lib/searches";
import { SessionContext, type Session, type SessionStatus } from "@/lib/session";

type Outcome =
    { me: Me } | { status: Exclude<SessionStatus, "loading" | "authed">; error: unknown };

/** Only a refusal means signed out: the session may still be good when the API can't check it
    (auth_unavailable) or is down (no answer, any other 5xx), and sending the recruiter to sign in
    again then would only fail. A 401, or anything unexpected, counts as signed out, so the page
    never hangs on a loader. */
function failed(error: unknown): Outcome {
    if (isAuthUnavailable(error)) return { status: "unavailable", error };
    return { status: isUnreachable(error) ? "offline" : "anon", error };
}

async function load(): Promise<Outcome> {
    try {
        if (!(await getAuth().hasSession())) return { status: "anon", error: null };
    } catch (error) {
        return failed(error);
    }
    try {
        return { me: await getMe() };
    } catch (error) {
        return failed(error);
    }
}

export function SessionProvider({ children }: { children: ReactNode }) {
    const [status, setStatus] = useState<SessionStatus>("loading");
    const [me, setMe] = useState<Me | null>(null);
    const statusRef = useRef(status);
    // Set while the session is ending (or about to, with `signOut`'s `before`), so a 401 from a
    // request still in flight, or a second sign-out, can't send the recruiter somewhere else.
    const leaving = useRef(false);

    useEffect(() => {
        statusRef.current = status;
    }, [status]);

    const apply = useCallback((outcome: Outcome) => {
        if ("me" in outcome) {
            leaving.current = false;
            setMe(outcome.me);
            setStatus("authed");
            return { me: outcome.me, error: null };
        }
        setMe(null);
        setStatus(outcome.status);
        return { me: null, error: outcome.error };
    }, []);

    const refresh = useCallback(() => load().then(apply), [apply]);

    const end = useCallback(async (to: string, before?: () => Promise<void>) => {
        if (leaving.current) return;
        leaving.current = true;
        let destination = to;
        if (before) {
            try {
                await before();
            } catch (error) {
                if (!isUnauthorized(error)) {
                    leaving.current = false;
                    throw error;
                }
                // The session had already ended, and the 401 handler was held back meanwhile.
                destination = signInPath(window.location.pathname + window.location.search);
            }
        }
        try {
            await getAuth().signOut();
        } catch {
            // The local session is cleared either way.
        }
        resetSearches();
        cardStore.reset();
        setMe(null);
        setStatus("anon");
        navigate(destination, { replace: true });
    }, []);

    useEffect(() => {
        const unsetToken = setTokenSource(() => getAuth().getToken());
        // A 401 while signed in: the session ended under us. Back to sign in, remembering the page.
        const unsetHandler = setUnauthorizedHandler(() => {
            if (statusRef.current !== "authed") return;
            end(signInPath(window.location.pathname + window.location.search)).catch(
                () => undefined,
            );
        });
        let live = true;
        load()
            .then((outcome) => live && apply(outcome))
            .catch(() => undefined);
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
        setMe((current) =>
            current
                ? {
                      ...current,
                      user: {
                          ...current.user,
                          paused_at: pausedAt,
                          paused_by: pausedAt ? "you" : null,
                      },
                  }
                : current,
        );
    }, []);

    const signOut = useCallback(
        (to = "/signin", before?: () => Promise<void>) => end(to, before),
        [end],
    );

    const value = useMemo<Session>(
        () => ({ status, me, refresh, setRules, setPaused, signOut }),
        [status, me, refresh, setRules, setPaused, signOut],
    );
    return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}
