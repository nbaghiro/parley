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

export const MARKETING_HEADING = "Tell Parley who you're hiring. Approve what it sends.";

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

/** A new recruiter at a demo stage, with rows of its own and a token for it. With
    `brief: false` it has no seeded morning summary, so the worker's brief job writes today's. */
export async function newAccount(request: APIRequestContext, stage: Stage, options: { brief?: boolean } = {}): Promise<SeededAccount> {
  const response = await request.post(`${API_URL}/api/dev/accounts`, { data: { stage, ...options } });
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
  // The card appears only after the thread page and then the card data have loaded, two round
  // trips that share the API with the worker and every other spec's requests. Under a full
  // parallel run that takes longer than the default 5s, so this waits as long as the other
  // worker-dependent helpers do.
  await expect(planCard(page, search.title).first()).toBeVisible({ timeout: 15_000 });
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
  await expect(page.getByRole("button", { name: "Send", exact: true })).toBeEnabled();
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

/* ---------- outreach (M4) ---------- */

/** The approved person on the active account's Payments search with an intro draft waiting
    (api/app/demo.py), and its subject. */
export const PRIYA = "Priya Natarajan";
export const INTRO_SUBJECT = "Senior backend role on payments at Northwind";

type MessageRow = { id: string; channel: string; speaker: string; subject: string | null; body: string; status: string | null; due_at: string | null; sent_at: string | null };

/** A candidate's email and LinkedIn messages, through the real API. */
export async function messagesOf(request: APIRequestContext, account: { token: string }, candidateId: string): Promise<MessageRow[]> {
  const page = await apiGet<{ messages: MessageRow[] }>(request, account, `/api/messages?candidate=${encodeURIComponent(candidateId)}`);
  return page.messages;
}

/** A candidate's id by name, from the search's people card with `filter` (approved, proposed, ...). */
export async function candidateId(request: APIRequestContext, account: { token: string }, searchId: string, name: string, filter = "all"): Promise<string> {
  const card = await cardData(request, account, `people:search:${searchId}:${filter}:50`);
  const rows = (card.rows ?? []) as { candidate_id: string; name: string }[];
  const row = rows.find((r) => r.name === name);
  if (!row) throw new Error(`${name} isn't on the ${filter} people card`);
  return row.candidate_id;
}

/** The active account on its Payments search with Priya's sheet open and her intro draft loaded. */
export async function onPriyaDraft(page: Page, request: APIRequestContext) {
  const account = await newAccount(request, "active");
  const searches = await apiGet<SearchSummary[]>(request, account, "/api/searches");
  const search = searches.find((s) => s.title === PAYMENTS_TITLE && s.status === "live");
  if (!search) throw new Error(`${account.email} has no live Payments search`);
  const priya = await candidateId(request, account, search.id, PRIYA);
  const draft = (await messagesOf(request, account, priya)).find((m) => m.status === "draft" && m.channel === "email" && m.speaker === "writer" && !m.subject?.startsWith("Re:"));
  if (!draft) throw new Error(`${PRIYA} has no intro draft`);
  await openAs(page, account, `/searches/${search.id}?candidate=${priya}`);
  const card = draftCard(page, PRIYA);
  await expect(card).toBeVisible();
  return { account, search, priya, draft, card };
}

/** A draft card by the person it's to ("Intro email to Priya Natarajan", "LinkedIn note to ..."). */
export function draftCard(page: Page, name: string) {
  return page.getByRole("region", { name: new RegExp(`to ${name}$`) }).and(page.locator('[data-card="draft"]'));
}

/** Polls the API until `check` passes, for work the worker does on its one-second tick. */
export async function eventually<T>(read: () => Promise<T>, check: (value: T) => boolean, timeout = 15_000): Promise<T> {
  const until = Date.now() + timeout;
  let value = await read();
  while (!check(value)) {
    if (Date.now() > until) throw new Error(`timed out waiting; last value: ${JSON.stringify(value)}`);
    await new Promise((r) => setTimeout(r, 300));
    value = await read();
  }
  return value;
}

/* ---------- send checks and Gmail states (M4) ---------- */

/** A request with the account's token, through the real API, for setting up what a spec needs. */
export async function apiCall(request: APIRequestContext, account: { token: string }, method: "POST" | "PUT" | "PATCH" | "DELETE", path: string, data?: unknown) {
  return request.fetch(`${API_URL}${path}`, { method, headers: { Authorization: `Bearer ${account.token}` }, data });
}

export type Rules = { approval: string; daily_limit: number; quiet_hours: { from: string; to: string; tz: string }; footer: { name: string; address: string }; [key: string]: unknown };

/** Changes the account's rules through PUT /api/settings, as Settings saves them. */
export async function changeRules(request: APIRequestContext, account: { token: string }, change: (rules: Rules) => Rules): Promise<Rules> {
  const rules = change(await apiGet<Rules>(request, account, "/api/settings"));
  const response = await apiCall(request, account, "PUT", "/api/settings", rules);
  expect(response.ok(), await response.text()).toBe(true);
  return rules;
}

export const TORONTO = "America/Toronto";

/** "HH:MM" on a 24-hour clock in `tz`. */
export function clockIn(at: Date, tz = TORONTO): string {
  return new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(at);
}

/** Quiet hours from an hour ago to an hour from now in `tz`, so they cover now whatever the time. */
export function quietAroundNow(tz = TORONTO): Rules["quiet_hours"] {
  const now = Date.now();
  return { from: clockIn(new Date(now - 3600_000), tz), to: clockIn(new Date(now + 3600_000), tz), tz };
}

/** The same start and end: no quiet hours, so an approved email goes on the worker's next tick. */
export const NO_QUIET: Rules["quiet_hours"] = { from: "00:00", to: "00:00", tz: TORONTO };

/** "at 2:30 PM", "tomorrow at 8:30 AM" or "Dec 2 at 8:30 AM" for `iso`, worked out in the
    browser's time zone the way the draft card's status line says it (src/cards/draft.ts). */
export async function sendsAt(page: Page, iso: string): Promise<string> {
  return page.evaluate((value) => {
    const date = new Date(value);
    const now = new Date();
    const time = date.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
    if (date.toDateString() === now.toDateString()) return `at ${time}`;
    const tomorrow = new Date(now);
    tomorrow.setDate(now.getDate() + 1);
    if (date.toDateString() === tomorrow.toDateString()) return `tomorrow at ${time}`;
    return `${date.toLocaleDateString("en-US", { month: "short", day: "numeric" })} at ${time}`;
  }, iso);
}

export type OutboxRow = { message_id: string; candidate_id: string; to: string; sender: string; subject: string; text: string; unsubscribe_url: string };

/** What the fake Gmail sent for the account (GET /api/dev/outbox). */
export async function outboxOf(request: APIRequestContext, account: { token: string }): Promise<OutboxRow[]> {
  return apiGet<OutboxRow[]>(request, account, "/api/dev/outbox");
}

/** Makes the fake consent screen come back with something other than a good grant: `change`
    edits the consent URL the real start route answers (the fake Gmail reads the code, see
    api/app/providers/fake_outreach.py), and the real callback answers it. */
export async function consentWith(page: Page, change: (url: URL) => void): Promise<void> {
  await page.route("**/api/connections/gmail/start**", async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as { url: string };
    const url = new URL(body.url);
    change(url);
    await route.fulfill({ response, json: { ...body, url: url.toString() } });
  });
}

/** Sets the fake Gmail's code in the consent URL ("fake-gmail-revoked", "fake-gmail-bad", ...). */
export function withCode(code: string): (url: URL) => void {
  return (url) => url.searchParams.set("code", code);
}

/** In Settings: disconnects Gmail, then connects it again through the consent screen with
    `code`, and waits to be back on Settings. */
export async function reconnectGmailWith(page: Page, code: string): Promise<void> {
  await page.goto("/settings");
  const gmail = page.getByRole("region", { name: "Gmail" });
  // Wait for the connections to load before deciding whether there's one to disconnect.
  await expect(gmail.getByTestId("gmail-status")).toBeVisible();
  await expect(gmail).not.toHaveAttribute("aria-busy", "true", { timeout: 15_000 });
  if (await gmail.getByRole("button", { name: "Disconnect" }).count()) {
    await gmail.getByRole("button", { name: "Disconnect" }).click();
    await gmail.getByRole("button", { name: "Disconnect" }).last().click();
    await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
  }
  await consentWith(page, withCode(code));
  await gmail.getByRole("button", { name: /Connect Gmail|Reconnect Gmail/ }).click();
  await expect(page.getByRole("region", { name: "Gmail" }).getByRole("status")).toHaveText(/^Gmail is connected\./, { timeout: 15_000 });
  await page.unroute("**/api/connections/gmail/start**");
}

/** The outreach demo account on its live search's thread, with the draft cards loaded. */
export async function onOutreachSearch(page: Page, request: APIRequestContext): Promise<{ account: SeededAccount; search: SearchSummary }> {
  const account = await newAccount(request, "outreach");
  const searches = await apiGet<SearchSummary[]>(request, account, "/api/searches");
  const search = searches.find((s) => s.status === "live");
  if (!search) throw new Error(`${account.email} has no live search`);
  await openAs(page, account, `/searches/${search.id}`);
  await expect(thread(page).locator('[data-card="draft"]').first()).toBeVisible();
  return { account, search };
}

/** A draft card in the conversation by the person it's to. */
export function threadDraft(page: Page, name: string) {
  return thread(page).getByRole("region", { name: new RegExp(`to ${name}$`) }).and(page.locator('[data-card="draft"]'));
}

/** A notice in the conversation by its text. */
export function threadNotice(page: Page, text: string | RegExp) {
  return thread(page).locator('[data-card="notice"]').filter({ hasText: text });
}

/* ---------- replies and Needs you (M5) ---------- */

export type CardRefRow = { type: string; ref: string; key: string };

/** Every card reference GET /api/needs lists for the account, whatever its grouping. */
export async function needsRefs(request: APIRequestContext, account: { token: string }): Promise<CardRefRow[]> {
  const body = await apiGet<unknown>(request, account, "/api/needs");
  const found: CardRefRow[] = [];
  const walk = (value: unknown) => {
    if (Array.isArray(value)) return value.forEach(walk);
    if (!value || typeof value !== "object") return;
    const v = value as Record<string, unknown>;
    const inner = v.card && typeof v.card === "object" ? (v.card as Record<string, unknown>) : v;
    if (typeof inner.type === "string" && typeof inner.ref === "string") {
      const key = typeof inner.key === "string" ? inner.key : `${inner.type}:${inner.ref}`;
      if (!found.some((f) => f.key === key)) found.push({ type: inner.type, ref: inner.ref, key });
      return;
    }
    Object.values(v).forEach(walk);
  };
  walk(body);
  return found;
}

export type ReplyCardData = {
  message_id: string;
  candidate: { id: string; name: string; stage?: string };
  intent: string | null;
  state: string;
  answer: { message_id: string; body: string; subject?: string | null; status: string } | null;
  [key: string]: unknown;
};

/** The open replies Needs you lists, with their reply card data, read through the real API. */
export async function openReplies(request: APIRequestContext, account: { token: string }): Promise<ReplyCardData[]> {
  const refs = (await needsRefs(request, account)).filter((r) => r.type === "reply");
  const cards = await Promise.all(refs.map((r) => cardData(request, account, r.key)));
  return (cards as unknown as ReplyCardData[]).filter((c) => c.state === "open");
}

/** An open reply with an answer drafted: a fresh outreach-stage account, whose intro to Tomás
    went out two days ago, gets a question back from him through the fake Gmail, and the worker
    records it and has the Writer draft an answer (FakeLLM). */
export async function replyWithAnswer(request: APIRequestContext): Promise<{ account: SeededAccount; reply: ReplyCardData }> {
  // The replies demo stage has one waiting already; delivering one is the fallback.
  const seeded = await newAccount(request, "replies");
  const waiting = (await openReplies(request, seeded)).find((r) => r.answer && r.answer.status === "draft" && r.answer.body.trim());
  if (waiting) return { account: seeded, reply: waiting };
  const account = await newAccount(request, "outreach");
  const searches = await apiGet<SearchSummary[]>(request, account, "/api/searches");
  const search = searches.find((s) => s.status === "live");
  if (!search) throw new Error(`${account.email} has no live search`);
  const tomas = await candidateId(request, account, search.id, "Tomás Alvarez");
  await deliverReply(request, account, tomas, "Thanks for reaching out. What does the on-call rotation look like on this team?");
  const replyId = (
    await eventually(
      () => messagesOf(request, account, tomas),
      (rows) => rows.some((m) => m.speaker === "candidate"),
    )
  ).find((m) => m.speaker === "candidate")!.id;
  const reply = await eventually(
    () => replyData(request, account, replyId),
    (r) => r.state === "open" && r.answer !== null && r.answer.status === "draft",
    20_000,
  );
  return { account, reply };
}

/** A reply card by the person who replied. */
export function replyCard(page: Page, name: string) {
  return page.getByRole("region", { name: `${name} replied`, exact: true }).and(page.locator('[data-card="reply"]'));
}

/** A reply card's data by its inbound message, through the real API. */
export async function replyData(request: APIRequestContext, account: { token: string }, messageId: string): Promise<ReplyCardData> {
  return (await cardData(request, account, `reply:message:${messageId}`)) as unknown as ReplyCardData;
}

export type InboxKind = "reply" | "auto_reply" | "bounce" | "complaint" | "unrelated";
export type Delivered = { gmail_id: string; thread_id: string; replies: string[]; bounces: number; caught_up: boolean; seen: number };

/** Has the fake Gmail deliver a message into the recruiter's mailbox (POST /api/dev/gmail/inbox)
    about the last email sent to the candidate: a `reply` or an `auto_reply` on its thread (from
    `sender` instead of the candidate, for someone else writing on the thread), a `bounce` or a
    `complaint` about it, or an `unrelated` email. The mail job reads it before this returns;
    the worker reads a reply and drafts the answer on its next tick. With `catch_up` that read
    catches up instead, relisting the last week of mail on Parley's threads, as after a gap
    longer than Gmail keeps history for. */
export async function deliverToInbox(
  request: APIRequestContext,
  account: { token: string },
  kind: InboxKind,
  candidateId: string,
  extra: { body?: string; sender?: string; catch_up?: boolean } = {},
): Promise<Delivered> {
  const response = await apiCall(request, account, "POST", "/api/dev/gmail/inbox", { kind, candidate_id: candidateId, ...extra });
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as Delivered;
}

/** A reply from the candidate on the thread of the last email sent to them. */
export async function deliverReply(request: APIRequestContext, account: { token: string }, candidateId: string, body: string): Promise<void> {
  await deliverToInbox(request, account, "reply", candidateId, { body });
}

/** A fresh outreach-stage account and Tomás Alvarez on its live search, written to two days ago
    with a follow-up approved for later (api/app/demo.py). */
export async function outreachTomas(request: APIRequestContext): Promise<{ account: SeededAccount; search: SearchSummary; tomas: string; followUp: MessageRow }> {
  const account = await newAccount(request, "outreach");
  const search = (await apiGet<SearchSummary[]>(request, account, "/api/searches")).find((s) => s.status === "live");
  if (!search) throw new Error(`${account.email} has no live search`);
  const tomas = await candidateId(request, account, search.id, "Tomás Alvarez");
  const followUp = (await messagesOf(request, account, tomas)).find((m) => m.status === "approved");
  if (!followUp) throw new Error("Tomás has no follow-up approved");
  return { account, search, tomas, followUp };
}

/** The candidate's reply the mail job recorded, once it's there. */
export async function recordedReply(request: APIRequestContext, account: { token: string }, candidateId: string): Promise<MessageRow> {
  const rows = await eventually(
    () => messagesOf(request, account, candidateId),
    (list) => list.some((m) => m.speaker === "candidate"),
    20_000,
  );
  return rows.filter((m) => m.speaker === "candidate").at(-1)!;
}

/** The reply card once the reply job has finished with it: read (or reading failed) and, when
    `answered`, with the answer drafted. */
export async function readReply(request: APIRequestContext, account: { token: string }, replyId: string, answered: boolean): Promise<ReplyCardData> {
  return eventually(
    () => replyData(request, account, replyId),
    (r) => (r.intent !== null || r.reading_failed === true) && (!answered || r.answer !== null),
    20_000,
  );
}

/** The Writer's messages in a search's conversation, through the real API. */
export async function writerPosts(request: APIRequestContext, account: { token: string }, searchId: string): Promise<{ id: string; body: string; cards: { type: string; ref: string }[] }[]> {
  const page = await apiGet<{ messages: { id: string; speaker: string; body: string; cards: { type: string; ref: string }[] }[] }>(request, account, `/api/messages?search=${encodeURIComponent(searchId)}`);
  return page.messages.filter((m) => m.speaker === "writer");
}

/** The account's never-contact list, through the real API. */
export async function blocksOf(request: APIRequestContext, account: { token: string }): Promise<{ id: string; value: string; reason: string }[]> {
  return apiGet(request, account, "/api/blocks");
}

/** The Needs you review list's items, in order, by card key. */
export function reviewItems(page: Page) {
  return page.locator("[data-review-item]");
}

/** Opens the demo accounts dialog on sign-in or sign-up (local builds only) the way a developer
    does, by typing "demo" outside a field. It holds the "Sign in as" list and the any-address form. */
export async function openDemoAccounts(page: Page): Promise<void> {
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.evaluate(() => (document.activeElement instanceof HTMLElement ? document.activeElement.blur() : undefined));
  await page.keyboard.type("demo");
  await expect(page.getByRole("heading", { name: "Demo accounts" })).toBeVisible();
}

/** Signs up through the production screens on the dev adapter: name and address, then any code. */
export async function signUpWithCode(page: Page, account: { name: string; email: string }): Promise<void> {
  await page.getByLabel("Name").fill(account.name);
  await page.getByLabel("Work email").fill(account.email);
  await page.getByRole("button", { name: "Email me a code" }).click();
  await page.getByLabel("Code").fill("123456");
  await page.getByRole("button", { name: "Create account" }).click();
}

