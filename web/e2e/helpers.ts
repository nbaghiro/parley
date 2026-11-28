/* Shared helpers for the end-to-end specs. They run against the real API and a real Postgres
   (scripts/e2e.sh: the API on :8033 with the dev issuer, a fresh parley_e2e_test database with
   the demo accounts) and the web app with VITE_AUTH_PROVIDER=dev. Nothing here fakes the API.

   Specs that change data sign in as an account of their own, created at a demo stage with
   POST /api/dev/accounts, so specs can run in parallel without seeing each other's rows. */

import { expect, type APIRequestContext, type Page } from "@playwright/test";

import type { components } from "../src/lib/api/schema";

export const API_URL = process.env.E2E_API_URL ?? "http://localhost:8033";

export type Stage = components["schemas"]["DemoAccount"]["key"];
export type DemoAccount = components["schemas"]["DemoAccount"];
export type SeededAccount = components["schemas"]["SeededAccount"];

/** The key the dev adapter keeps its session under (src/lib/auth/dev.ts). */
export const DEV_SESSION_KEY = "parley.dev.session";

export const MARKETING_HEADING = "Paste a job description. Approve who Parley finds and what it sends.";

/** The demo accounts `make seed` created, as the API lists them. */
export async function demoAccounts(request: APIRequestContext): Promise<DemoAccount[]> {
  const response = await request.get(`${API_URL}/api/dev/accounts`);
  expect(response.ok(), "the e2e API must run with AUTH_DEV_ISSUER=true").toBe(true);
  return (await response.json()) as DemoAccount[];
}

export type SearchSummary = components["schemas"]["SearchSummary"];

/** The searches an account owns, read from the real API with a token from the dev issuer. */
export async function searchesOf(request: APIRequestContext, account: { email: string; name: string }): Promise<SearchSummary[]> {
  const minted = await request.post(`${API_URL}/api/dev/token`, { data: { email: account.email, name: account.name } });
  expect(minted.ok(), await minted.text()).toBe(true);
  const { token } = (await minted.json()) as { token: string };
  const response = await request.get(`${API_URL}/api/searches`, { headers: { Authorization: `Bearer ${token}` } });
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as SearchSummary[];
}

/** A new recruiter at a demo stage, with rows of its own and a token for it. */
export async function newAccount(request: APIRequestContext, stage: Stage): Promise<SeededAccount> {
  const response = await request.post(`${API_URL}/api/dev/accounts`, { data: { stage } });
  expect(response.status(), await response.text()).toBe(201);
  return (await response.json()) as SeededAccount;
}

/** Opens `path` already signed in as the account, the way the dev adapter remembers a session. */
export async function openAs(page: Page, account: { email: string; name: string; token: string }, path = "/"): Promise<void> {
  await page.goto("/signin");
  await page.evaluate(
    ([key, value]) => window.localStorage.setItem(key, value),
    [DEV_SESSION_KEY, JSON.stringify({ email: account.email, name: account.name, token: account.token })] as const,
  );
  await page.goto(path);
}

/** A seeded account at `stage`, signed in, on `path`. */
export async function signedInAt(page: Page, request: APIRequestContext, stage: Stage, path = "/"): Promise<SeededAccount> {
  const account = await newAccount(request, stage);
  await openAs(page, account, path);
  return account;
}

export function firstName(name: string): string {
  return name.trim().split(/\s+/)[0] ?? name;
}

/** Today's question for a recruiter. */
export function todayHeading(page: Page, name: string) {
  return page.getByRole("heading", { name: `What should we work on, ${firstName(name)}?` });
}

/** A unique address on example.com for a new recruiter. */
export function uniqueEmail(prefix: string): string {
  return `${prefix}.${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}@example.com`;
}
