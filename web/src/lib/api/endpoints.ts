/* The routes the screens call, on the typed client. Request and response shapes come from
   schema.d.ts, so a change to the API that the web app doesn't follow fails `tsc`. Each function
   returns the response data or throws an ApiError. */

import type { Rules } from "@/lib/rules";

import { api, type Schema } from "./client";
import { unwrap } from "./http";

export type User = Schema<"UserOut">;
export type ConnectionSummary = Schema<"ConnectionSummary">;
export type Me = Schema<"Me">;
export type SearchSummary = Schema<"SearchSummary">;
export type SearchStatus = SearchSummary["status"];
export type SignupResult = Schema<"SignupResult">;

export function totalNeeds(searches: readonly SearchSummary[]): number {
  return searches.reduce((sum, s) => sum + s.needs, 0);
}

/* ---------- auth ---------- */

export type SignupInput = Schema<"SignupBody">;

export function signup(input: SignupInput): Promise<SignupResult> {
  return unwrap(api.POST("/api/signup", { body: input }));
}

export function login(email: string, password: string): Promise<Me> {
  return unwrap(api.POST("/api/login", { body: { email, password } }));
}

export async function logout(): Promise<void> {
  await unwrap(api.POST("/api/logout"));
}

/** Confirms the address. The link alone isn't enough: the API also wants the password the
    account was created with, and signs the recruiter in only on the request that confirms it. */
export async function verifyEmail(token: string, password: string): Promise<Me> {
  // The route answers Me for `{token, password}` and Accepted for `{email}`.
  return (await unwrap(api.POST("/api/verify", { body: { token, password } }))) as Me;
}

/** Sends the verification link again. Answers 202 whether or not the address has an account. */
export async function resendVerification(email: string): Promise<void> {
  await unwrap(api.POST("/api/verify", { body: { email } }));
}

export async function requestReset(email: string): Promise<void> {
  await unwrap(api.POST("/api/reset", { body: { email } }));
}

export async function resetPassword(token: string, password: string): Promise<Me> {
  // The route answers Me for `{token, password}` and Accepted for `{email}`.
  return (await unwrap(api.POST("/api/reset", { body: { token, password } }))) as Me;
}

export function getMe(): Promise<Me> {
  return unwrap(api.GET("/api/me"));
}

/* ---------- app ---------- */

export function listSearches(): Promise<SearchSummary[]> {
  return unwrap(api.GET("/api/searches"));
}

export function getSettings(): Promise<Rules> {
  return unwrap(api.GET("/api/settings"));
}

export function saveSettings(rules: Rules): Promise<Rules> {
  return unwrap(api.PUT("/api/settings", { body: rules }));
}
