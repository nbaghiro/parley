/* Gmail (plan 9, M4): the recruiter connects their own Gmail so approved emails send from it and
   replies can be read. The grant is Google's OAuth consent screen, separate from signing in.

   The API's routes are bearer-authenticated, so the browser can't simply be pointed at the start
   route. Instead:

   1. `GET /api/connections/gmail/start?return_to=<path>` (with the bearer token) answers
      `{url}`: Google's consent screen, with a signed `state` that carries the recruiter and the
      path to come back to.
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

import { request } from "./conversation";
import type { Connection } from "./connections";

export const GMAIL_PARAM = "gmail";

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** The consent URL from the start route's answer, if it's one the browser may follow: http or
    https only, so a bad answer can't run script through `javascript:`. */
export function consentUrl(body: unknown, origin: string = window.location.origin): string | null {
  const raw = typeof body === "string" ? body : isObject(body) ? body.url ?? body.redirect ?? body.authorize_url : null;
  if (typeof raw !== "string" || !raw.trim()) return null;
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
  const body = await request<unknown>("GET", `/api/connections/gmail/start?return_to=${encodeURIComponent(path)}`);
  const url = consentUrl(body);
  if (!url) throw new Error("The Gmail connection couldn't be started.");
  return url;
}

/** Starts the connection and leaves the page for Google's consent screen. */
export async function connectGmail(returnTo: string, go: (url: string) => void = (url) => window.location.assign(url)): Promise<void> {
  go(await startGmail(returnTo));
}

export type GmailFinish = { outcome: "connected" | "denied" | "failed"; reason: string | null; location: string };

/** Where to go after a failed callback that couldn't reach the API at all. */
export const FINISH_FAILED = "/settings?gmail=failed";

/** A same-site path from the callback's answer, or Settings with a failure for anything else. */
export function finishLocation(body: unknown): string {
  const location = isObject(body) ? body.location : null;
  if (typeof location !== "string" || !location.startsWith("/") || location.startsWith("//") || location.includes("\\")) return FINISH_FAILED;
  return location;
}

// One post per state, so a remount (React's development double effect, say) doesn't spend the
// state twice and read its own replay as a failure.
const finishing = new Map<string, Promise<string>>();

/** Hands what Google sent back to `/connect/gmail` to the API and answers the path to go to. */
export function finishGmail(search: URLSearchParams): Promise<string> {
  const body = { state: search.get("state") ?? "", code: search.get("code") ?? "", error: search.get("error") ?? "" };
  const key = `${body.state}|${body.code}|${body.error}`;
  let pending = finishing.get(key);
  if (!pending) {
    pending = request<unknown>("POST", "/api/connections/gmail/callback", { json: body }).then(finishLocation, () => FINISH_FAILED);
    finishing.set(key, pending);
  }
  return pending;
}

export async function disconnectGmail(): Promise<void> {
  await request<unknown>("DELETE", "/api/connections/gmail");
}

export type GmailOutcome = { tone: "good" | "bad"; text: string };

/** What `?gmail=` on the page after the callback says happened, or null when it isn't there. */
export function gmailOutcome(search: URLSearchParams): GmailOutcome | null {
  const value = search.get(GMAIL_PARAM);
  if (!value) return null;
  if (value === "connected" || value === "ok") {
    return { tone: "good", text: "Gmail is connected. Approved emails send from it, and Parley reads replies to them." };
  }
  const reason = search.get("reason");
  if (value === "denied" || value === "access_denied" || value === "cancelled") {
    if (reason === "scope") {
      return { tone: "bad", text: "Gmail wasn't connected because a permission was left unticked. Try again and allow both permissions." };
    }
    return { tone: "bad", text: "Gmail wasn't connected because access wasn't granted. Try again and allow both permissions." };
  }
  if (reason === "expired") {
    return { tone: "bad", text: "Gmail wasn't connected because the link from Google expired. Connect it again." };
  }
  if (reason === "account") {
    return { tone: "bad", text: "Gmail wasn't connected because that link was started from a different Parley account. Connect it from your own Settings." };
  }
  if (reason === "used") {
    return { tone: "bad", text: "Gmail wasn't connected because that link from Google was already used. Connect it again." };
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
export function gmailLine(connection: Connection | undefined): { text: string; tone: "good" | "bad" | "neutral" } {
  if (!connection) return { text: "Not connected", tone: "neutral" };
  if (connection.status === "failed") {
    return { text: "Gmail stopped accepting Parley's access. Reconnect it to keep sending.", tone: "bad" };
  }
  return { text: connection.handle ? `Connected as ${connection.handle}` : "Connected", tone: "good" };
}
