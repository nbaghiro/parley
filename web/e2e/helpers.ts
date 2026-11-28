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

/** A job description FakeLLM's Planner turns into a plan (api/app/agents/fake.py reads the first
    line as the title, "<Company> is hiring", the cities, the salary and the years). */
export const JOB_DESCRIPTION = [
  "Staff Data Engineer",
  "Lakeview is hiring a Staff Data Engineer to build the pipelines behind its pricing platform. The role is based in",
  "Vancouver or remote in Canada and pays $180k to $210k CAD. You need 7+ years of experience with Python and SQL,",
  "and experience running Airflow and Spark in production.",
].join("\n");

/** The title FakeLLM gives a plan written from JOB_DESCRIPTION. */
export const JOB_TITLE = "Staff Data Engineer";

/** The account's only (or newest) search, read from the real API. */
export async function firstSearch(request: APIRequestContext, account: SeededAccount): Promise<SearchSummary> {
  const response = await request.get(`${API_URL}/api/searches`, { headers: { Authorization: `Bearer ${account.token}` } });
  expect(response.ok(), await response.text()).toBe(true);
  const [search] = (await response.json()) as SearchSummary[];
  if (!search) throw new Error(`${account.email} has no search`);
  return search;
}

/** A new draft search for the account, made through the real API. */
export async function createSearch(request: APIRequestContext, account: SeededAccount): Promise<{ id: string; title: string }> {
  const response = await request.post(`${API_URL}/api/searches`, { headers: { Authorization: `Bearer ${account.token}` }, data: {} });
  expect(response.status(), await response.text()).toBe(201);
  return (await response.json()) as { id: string; title: string };
}

/** A drafting-stage account signed in on its search's thread, with the plan card loaded. */
export async function onDraftSearch(page: Page, request: APIRequestContext): Promise<{ account: SeededAccount; search: SearchSummary }> {
  const account = await newAccount(request, "drafting");
  const search = await firstSearch(request, account);
  await openAs(page, account, `/searches/${search.id}`);
  await expect(planCard(page, search.title).first()).toBeVisible();
  return { account, search };
}

/** A plan card by its title. */
export function planCard(page: Page, title: string) {
  return page.getByRole("region", { name: `Plan: ${title}`, exact: true });
}

/** The conversation's log. */
export function thread(page: Page) {
  return page.getByRole("log", { name: "Conversation" });
}

/** Types `text` into the composer labelled `label` and sends it with Enter.

    The composer ignores Enter while Parley is still answering the last message (or a file is
    still uploading), so this waits for Send to be enabled first. Without the wait a spec that
    sends twice in a row races the first reply's stream and, under load, the second Enter is
    dropped. */
export async function send(page: Page, text: string, label = "Message Parley"): Promise<void> {
  const box = page.getByLabel(label);
  await box.fill(text);
  await expect(page.getByRole("button", { name: "Send" })).toBeEnabled();
  await box.press("Enter");
}

/* ---------- candidates (M3) ---------- */

/** The active demo account's live search, whose thread carries the proposed people card. */
export const PAYMENTS_TITLE = "Senior Backend Engineer, Payments";

/** The two people the active account's Payments search proposes (api/app/demo.py). */
export const PROPOSED = ["Maya Okafor", "Daniel Reyes"] as const;

/** GET a route as the account, through the real API. */
export async function apiGet<T>(request: APIRequestContext, account: { token: string }, path: string): Promise<T> {
  const response = await request.get(`${API_URL}${path}`, { headers: { Authorization: `Bearer ${account.token}` } });
  expect(response.ok(), `${path}: ${await response.text()}`).toBe(true);
  return (await response.json()) as T;
}

/** A card's own fields, read through GET /api/cards as the account. */
export async function cardData(request: APIRequestContext, account: { token: string }, key: string): Promise<Record<string, unknown>> {
  const [card] = await apiGet<Record<string, unknown>[]>(request, account, `/api/cards?ref=${encodeURIComponent(key)}`);
  if (!card) throw new Error(`no card for ${key}`);
  return card;
}

/** An active-stage account signed in on its live Payments search, with the people card loaded. */
export async function onActiveSearch(page: Page, request: APIRequestContext): Promise<{ account: SeededAccount; search: SearchSummary }> {
  const account = await newAccount(request, "active");
  const searches = await apiGet<SearchSummary[]>(request, account, "/api/searches");
  const search = searches.find((s) => s.title === PAYMENTS_TITLE && s.status === "live");
  if (!search) throw new Error(`${account.email} has no live Payments search`);
  await openAs(page, account, `/searches/${search.id}`);
  await expect(peopleCard(page).first()).toBeVisible();
  return { account, search };
}

/** The people card in the thread, by its title ("2 proposed people"), or any people card. */
export function peopleCard(page: Page, title?: string) {
  return title ? page.getByRole("region", { name: title, exact: true }) : page.locator('[data-card="people"]');
}

/** The candidate sheet. */
export function candidateSheet(page: Page) {
  return page.getByRole("dialog", { name: "Candidate" });
}

/** The candidate ids a people card lists, read through the real API. */
export async function peopleIds(request: APIRequestContext, account: { token: string }, searchId: string): Promise<Record<string, string>> {
  const card = await cardData(request, account, `people:search:${searchId}:proposed`);
  const rows = (card.rows ?? []) as { candidate_id: string; name: string }[];
  return Object.fromEntries(rows.map((r) => [r.name, r.candidate_id]));
}

/** A candidate's stage, read from their person card through the real API. */
export async function stageOf(request: APIRequestContext, account: { token: string }, candidateId: string): Promise<string> {
  const card = await cardData(request, account, `person:candidate:${candidateId}`);
  return String(card.stage);
}

/** The signed-in sidebar. */
export function sidebar(page: Page) {
  return page.getByRole("complementary", { name: "Sidebar" });
}

/** The needs counts the API reports: one search's and the total across searches. */
export async function needsOf(request: APIRequestContext, account: { token: string }, searchId: string): Promise<{ search: number; total: number }> {
  const all = await apiGet<SearchSummary[]>(request, account, "/api/searches");
  const one = all.find((s) => s.id === searchId);
  if (!one) throw new Error(`no search ${searchId}`);
  return { search: one.needs, total: all.reduce((sum, s) => sum + s.needs, 0) };
}

/** Checks the counts on screen, without a reload: the search's link in the sidebar and the
    Needs you badge. A count of zero shows no number. */
export async function expectSidebarCounts(page: Page, searchId: string, counts: { search: number; total: number }): Promise<void> {
  const side = sidebar(page);
  const link = side.getByRole("navigation", { name: "Searches" }).locator(`a[href="/searches/${searchId}"]`);
  await expect(link).toHaveText(counts.search > 0 ? new RegExp(`\\D${counts.search}$`) : /\D$/);
  await expect(side.getByRole("link", { name: /Needs you/ })).toHaveText(counts.total > 0 ? new RegExp(`^Needs you\\s*${counts.total}$`) : /^Needs you$/);
}

type LogPage = components["schemas"]["LogPage"];

/** A candidate's stage changes from the activity log (GET /api/log), oldest first. */
export async function stageChanges(request: APIRequestContext, account: { token: string }, candidateId: string): Promise<{ from: string; to: string; actor: string }[]> {
  const page = await apiGet<LogPage>(request, account, `/api/log?subject=${encodeURIComponent(`candidate:${candidateId}`)}`);
  return page.entries
    .filter((e) => e.verb === "stage.changed")
    .reverse()
    .map((e) => ({ from: String(e.data.from), to: String(e.data.to), actor: e.actor }));
}
