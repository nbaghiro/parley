/* The routes the screens call, on the typed client. Request and response shapes come from
   schema.d.ts, so a change to the API that the web app doesn't follow fails `tsc`. Each function
   returns the response data or throws an ApiError. */

import type { Rules } from "@/lib/rules";

import { api, type Schema } from "./client";
import { unwrap } from "./http";

/** The signed-in recruiter. Sign-in belongs to Neon Auth, so the user row carries no
    verification state of its own; the email is copied from the session's token. */
export type User = Omit<Schema<"UserOut">, "verified">;
export type ConnectionSummary = Schema<"ConnectionSummary">;
export type Me = Omit<Schema<"Me">, "user"> & { user: User };
export type SearchSummary = Schema<"SearchSummary">;
export type SearchStatus = SearchSummary["status"];

export function totalNeeds(searches: readonly SearchSummary[]): number {
  return searches.reduce((sum, s) => sum + s.needs, 0);
}

/* ---------- session ---------- */

/** The recruiter behind the session. The API creates the row on the first request. */
export function getMe(): Promise<Me> {
  return unwrap(api.GET("/api/me"));
}

/** Deletes the account: Parley's rows, files and workflows, the Gmail grant, and the sign-in
    account at Neon Auth. The API clears the session cookie too. */
export async function deleteAccount(): Promise<void> {
  await unwrap(api.DELETE("/api/me"));
}

/* ---------- app ---------- */

export function listSearches(): Promise<SearchSummary[]> {
  return unwrap(api.GET("/api/searches"));
}

/** Everything waiting on the recruiter, as one number, including notices of no search. */
export async function countNeeds(): Promise<number> {
  return (await unwrap(api.GET("/api/needs/count"))).total;
}

export function getSettings(): Promise<Rules> {
  return unwrap(api.GET("/api/settings"));
}

export function saveSettings(rules: Rules): Promise<Rules> {
  return unwrap(api.PUT("/api/settings", { body: rules }));
}

export type Usage = Schema<"Usage">;

/** Emails sent today against the daily limit, and whether it's quiet hours now. */
export function getUsage(signal?: AbortSignal): Promise<Usage> {
  return unwrap(api.GET("/api/settings/usage", { signal }));
}

/** "Pause everything": no sends and no new work in any search, until resumed. */
export async function pauseEverything(): Promise<string | null> {
  return (await unwrap(api.POST("/api/settings/pause"))).paused_at;
}

export async function resumeEverything(): Promise<string | null> {
  return (await unwrap(api.POST("/api/settings/resume"))).paused_at;
}
