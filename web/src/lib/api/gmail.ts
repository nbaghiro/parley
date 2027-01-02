/* Gmail (integrations.md section 4): the recruiter connects their own Gmail so approved emails send
   from it and replies can be read. The grant is Google's OAuth consent screen, separate from
   signing in.

   The API's routes are bearer-authenticated, so the browser can't simply be pointed at the start
   route. Instead:

   1. `GET /api/connections/gmail/start?return_to=<path>&origin=<this origin>` (with the bearer
      token) answers `{url}`: Google's consent screen, with a signed `state` that carries the
      recruiter, the path to come back to and the origin, when the API allows it.
   2. The browser goes to that URL. Google sends it back to this app at `/connect/gmail` with
      `code` and `state` (or `error`). That page posts them to `POST /api/connections/gmail/callback`
      with the bearer token, so the API can check that the signed-in recruiter is the one who
      started the flow; a consent link someone else started never connects to their account.
      The API stores the sealed token and answers `{outcome, reason, location}`, and the page
      goes to `location`: `<return_to>?gmail=connected`, or `?gmail=denied` (the recruiter said
      no; `reason=scope` when a permission was left unticked) or `?gmail=failed` (anything else;
      `reason=expired` for a stale link, `account` for one started from another account).
   3. The page reads `gmail=` once to say what happened, then drops it from the URL.

   Disconnecting is `DELETE /api/connections/gmail`. */

import { api, type Schema } from "./client";
import { unwrap, unwrapEmpty } from "./http";

export const GMAIL_PARAM = "gmail";

/** A connection as `GET /api/connections` lists it: provider, status and a handle such as the
    Gmail address. Gmail is the only one a recruiter connects. */
export type Connection = Schema<"ConnectionOut">;

export function listConnections(): Promise<Connection[]> {
    return unwrap(api.GET("/api/connections"));
}

/** The consent URL from the start route, if it's one the browser may follow: http or https only,
    so a bad answer can't run script through `javascript:`. */
export function consentUrl(raw: string, origin: string = window.location.origin): string | null {
    if (!raw.trim()) return null;
    let url: URL;
    try {
        url = new URL(raw.trim(), origin);
    } catch {
        return null;
    }
    return url.protocol === "https:" || url.protocol === "http:" ? url.toString() : null;
}

/** Asks the API for Google's consent screen, coming back to `returnTo` (a same-site path). */
export async function startGmail(returnTo: string): Promise<string> {
    const path = returnTo.startsWith("/") && !returnTo.startsWith("//") ? returnTo : "/settings";
    const { url } = await unwrap(
        api.GET("/api/connections/gmail/start", {
            params: { query: { return_to: path, origin: window.location.origin } },
        }),
    );
    const safe = consentUrl(url);
    if (!safe) throw new Error("The Gmail connection couldn't be started.");
    return safe;
}

/** Starts the connection and leaves the page for Google's consent screen. */
export async function connectGmail(
    returnTo: string,
    go: (url: string) => void = (url) => {
        window.location.assign(url);
    },
): Promise<void> {
    go(await startGmail(returnTo));
}

/** Where to go after a failed callback that couldn't reach the API at all. */
export const FINISH_FAILED = "/settings?gmail=failed";

/** The callback's `location` when it's a same-site path, or Settings with a failure. */
export function finishLocation(location: string): string {
    if (!location.startsWith("/") || location.startsWith("//") || location.includes("\\"))
        return FINISH_FAILED;
    return location;
}

// One post per state, so a remount (React's development double effect, say) doesn't spend the
// state twice and read its own replay as a failure.
const finishing = new Map<string, Promise<string>>();

/** Hands what Google sent back to `/connect/gmail` to the API and answers the path to go to. */
export function finishGmail(search: URLSearchParams): Promise<string> {
    const body = {
        state: search.get("state") ?? "",
        code: search.get("code") ?? "",
        error: search.get("error") ?? "",
    };
    const key = `${body.state}|${body.code}|${body.error}`;
    let pending = finishing.get(key);
    if (!pending) {
        pending = unwrap(api.POST("/api/connections/gmail/callback", { body })).then(
            (answer) => finishLocation(answer.location),
            () => FINISH_FAILED,
        );
        finishing.set(key, pending);
    }
    return pending;
}

export function disconnectGmail(): Promise<void> {
    return unwrapEmpty(
        api.DELETE("/api/connections/{provider}", { params: { path: { provider: "gmail" } } }),
    );
}

export interface GmailOutcome {
    tone: "good" | "bad";
    text: string;
}

/** What `?gmail=` on the page after the callback says happened, or null when it isn't there. */
export function gmailOutcome(search: URLSearchParams): GmailOutcome | null {
    const value = search.get(GMAIL_PARAM);
    if (!value) return null;
    if (value === "connected" || value === "ok") {
        return {
            tone: "good",
            text: "Gmail is connected. Approved emails send from it, and Parley reads replies to them.",
        };
    }
    const reason = search.get("reason");
    if (value === "denied" || value === "access_denied" || value === "cancelled") {
        if (reason === "scope") {
            return {
                tone: "bad",
                text: "Gmail wasn't connected because a permission was left unticked. Try again and allow both permissions.",
            };
        }
        return {
            tone: "bad",
            text: "Gmail wasn't connected because access wasn't granted. Try again and allow both permissions.",
        };
    }
    if (reason === "expired") {
        return {
            tone: "bad",
            text: "Gmail wasn't connected because the link from Google expired. Connect it again.",
        };
    }
    if (reason === "account") {
        return {
            tone: "bad",
            text: "Gmail wasn't connected because that link was started from a different Parley account. Connect it from your own Settings.",
        };
    }
    if (reason === "used") {
        return {
            tone: "bad",
            text: "Gmail wasn't connected because that link from Google was already used. Connect it again.",
        };
    }
    return { tone: "bad", text: "Gmail couldn't be connected. Try again in a minute." };
}

/** The same path without `?gmail=`, so a reload doesn't repeat the message. */
export function withoutGmailParam(href: string): string {
    const url = new URL(href, "http://parley.local");
    url.searchParams.delete(GMAIL_PARAM);
    url.searchParams.delete("reason");
    const query = url.searchParams.toString();
    return `${url.pathname}${query ? `?${query}` : ""}${url.hash}`;
}

/** The status line under Gmail in Settings. */
export function gmailLine(
    connection: (Pick<Connection, "status"> & { handle?: string }) | undefined,
): { text: string; tone: "good" | "bad" | "neutral" } {
    if (!connection) return { text: "Not connected", tone: "neutral" };
    if (connection.status === "failed") {
        return {
            text: "Gmail stopped accepting Parley's access. Reconnect it to keep sending.",
            tone: "bad",
        };
    }
    return {
        text: connection.handle ? `Connected as ${connection.handle}` : "Connected",
        tone: "good",
    };
}
