/* What every sign-in path does once the auth service says yes: load the recruiter from the API
   (which creates the row on the first visit) and go to the page they asked for, or to where
   their searches say to start. */

import { listSearches, type SearchSummary } from "@/lib/api/endpoints";
import { describeError, isUnauthorized } from "@/lib/api/http";
import { navigate, safeNext, useLocation } from "@/lib/router";
import { reloadSearches } from "@/lib/searches";
import { useSession } from "@/lib/session";

/** Where the app opens when no page was asked for. A recruiter whose only search is still being
    set up (a draft) or has just started running goes straight to it; everyone else starts on
    Today. This matches `lands` on the demo accounts in api/app/demo.py. */
export function landingFor(searches: readonly SearchSummary[]): string {
    const only = searches.length === 1 ? searches[0] : undefined;
    if (only && (only.status === "draft" || only.status === "running"))
        return `/searches/${encodeURIComponent(only.id)}`;
    return "/";
}

/** The page asked for, or where this recruiter's searches say to start. */
async function destination(next: string | null): Promise<string> {
    if (next) return safeNext(next);
    try {
        const searches = await listSearches();
        // Hand the list to the sidebar so it doesn't ask again.
        reloadSearches(() => Promise.resolve(searches)).catch(() => undefined);
        return landingFor(searches);
    } catch {
        return "/";
    }
}

const NOT_ACCEPTED =
    "You're signed in, but Parley's server didn't accept the session. Try again, and if it keeps happening, sign out and back in.";

/** Resolves with null when the recruiter is in, or with the line to show when they aren't. */
export function useFinishSignIn(): () => Promise<string | null> {
    const { refresh } = useSession();
    const { search } = useLocation();
    const next = search.get("next");
    return async () => {
        // Work out the destination before the session flips to signed in, so the gate never shows
        // Today on the way to a search. The token already works, so the API can answer.
        const to = await destination(next);
        const { me, error } = await refresh();
        if (me) {
            navigate(to, { replace: true });
            return null;
        }
        if (error === null || isUnauthorized(error)) return NOT_ACCEPTED;
        return describeError(error, "Your account couldn't be opened. Try again.");
    };
}
