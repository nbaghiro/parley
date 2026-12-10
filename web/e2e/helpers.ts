/* Shared helpers for the end-to-end specs. They run against the real stack (scripts/e2e.sh):
   Postgres, the Temporal dev server, the API on :8033 with the dev issuer and the Temporal
   worker, with FakeLLM, fake providers and TIME_SCALE so a sequence day lasts six seconds. The
   web app runs with VITE_AUTH_PROVIDER=dev. Nothing here fakes the API.

   Specs that change data sign in as an account of their own, created at a demo stage with
   POST /api/dev/accounts, so specs can run in parallel without seeing each other's rows. Setup a
   spec isn't about (connecting Gmail, adding a key, approving the people before the step under
   test) goes through the same API routes the buttons use, so the workflows see real changes. */

import { expect, type APIRequestContext, type Locator, type Page } from "@playwright/test";

import type { components } from "../src/lib/api/schema";

export const API_URL = process.env.E2E_API_URL ?? "http://localhost:8033";

type Schemas = components["schemas"];
export type Stage = Schemas["DemoAccount"]["key"];
export type DemoAccount = Schemas["DemoAccount"];
export type SeededAccount = Schemas["SeededAccount"];
export type SearchSummary = Schemas["SearchSummary"];
export type SearchOut = Schemas["SearchOut"];
export type Decision = Schemas["DecisionOut"];
export type PeopleRow = Schemas["PeopleRow"];
export type MessageOut = Schemas["MessageOut"];
export type TurnOut = Schemas["TurnOut"];
export type ActivityEntry = Schemas["ActivityEntry"];
export type Rules = Schemas["Rules-Output"];
type Autonomy = Rules["autonomy"];
type Token = { token: string };

/** The key the dev adapter keeps its session under (src/lib/auth/dev.ts). */
export const DEV_SESSION_KEY = "parley.dev.session";

export const MARKETING_HEADING = "Agentic recruiting, under your rules.";

/* ---------- accounts and signing in ---------- */

/** The demo accounts `make seed` created, as the API lists them. */
export async function demoAccounts(request: APIRequestContext): Promise<DemoAccount[]> {
  const response = await request.get(`${API_URL}/api/dev/accounts`);
  expect(response.ok(), "the e2e API must run with AUTH_DEV_ISSUER=true").toBe(true);
  return (await response.json()) as DemoAccount[];
}

/** The searches an account owns, read from the real API with a token from the dev issuer. */
export async function searchesOf(request: APIRequestContext, account: { email: string; name: string }): Promise<SearchSummary[]> {
  const minted = await request.post(`${API_URL}/api/dev/token`, { data: { email: account.email, name: account.name } });
  expect(minted.ok(), await minted.text()).toBe(true);
  return apiGet<SearchSummary[]>(request, (await minted.json()) as Token, "/api/searches");
}

/** A new recruiter at a demo stage, with rows of its own and a token for it. With
    `brief: false` it has no seeded morning brief, so the day's run writes today's. */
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

/** Opens the demo accounts dialog on sign-in or sign-up (local builds only) the way a developer
    does, by typing "demo" outside a field. It holds the "Sign in as" list and the any-address form. */
export async function openDemoAccounts(page: Page): Promise<void> {
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.evaluate(() => (document.activeElement instanceof HTMLElement ? document.activeElement.blur() : undefined));
  await page.keyboard.type("demo");
  await expect(page.getByRole("heading", { name: "Demo accounts" })).toBeVisible();
}

/** Signs up through the production screens on the dev adapter: name, address and any password,
    then any code. */
export async function signUpWithCode(page: Page, account: { name: string; email: string }): Promise<void> {
  await page.getByLabel("Name").fill(account.name);
  await page.getByLabel("Work email").fill(account.email);
  await page.getByLabel("Password").fill("any local password");
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page.getByLabel("Code").fill("123456");
  await page.getByRole("button", { name: "Create account" }).click();
}

/** Picks "System" as the theme before the page loads (the app is light until a theme is picked),
    so a test can check that a surface follows the scheme it emulates. */
export async function followSystemTheme(page: Page): Promise<void> {
  await page.addInitScript(() => {
    try {
      if (!localStorage.getItem("parley.theme")) localStorage.setItem("parley.theme", "system");
    } catch {
      // Storage blocked: the page stays light, and the test's assertion says so.
    }
  });
}

/** Signs out the way a recruiter does: Settings in the sidebar, then Sign out on that page. */
export async function signOutFromSettings(page: Page): Promise<void> {
  await sidebar(page).getByRole("link", { name: "Settings" }).click();
  await page.getByRole("main").getByRole("button", { name: "Sign out" }).click();
}

/* ---------- the API ---------- */

/** GET a route as the account, through the real API. */
export async function apiGet<T>(request: APIRequestContext, account: Token, path: string): Promise<T> {
  const response = await request.get(`${API_URL}${path}`, { headers: { Authorization: `Bearer ${account.token}` } });
  expect(response.ok(), `${path}: ${await response.text()}`).toBe(true);
  return (await response.json()) as T;
}

/** A request with the account's token, through the real API. */
export async function apiCall(request: APIRequestContext, account: Token, method: "POST" | "PUT" | "PATCH" | "DELETE", path: string, data?: unknown) {
  return request.fetch(`${API_URL}${path}`, { method, headers: { Authorization: `Bearer ${account.token}` }, data });
}

/** The same, expecting a 2xx, returning the JSON body (or null). */
export async function apiSend<T = unknown>(request: APIRequestContext, account: Token, method: "POST" | "PUT" | "PATCH" | "DELETE", path: string, data?: unknown): Promise<T> {
  const response = await apiCall(request, account, method, path, data);
  const text = await response.text();
  expect(response.ok(), `${method} ${path}: ${text}`).toBe(true);
  return (text ? JSON.parse(text) : null) as T;
}

/** Polls `read` until `check` passes, for work the worker does in the background. */
export async function eventually<T>(read: () => Promise<T>, check: (value: T) => boolean, timeout = 30_000, what = "the stack"): Promise<T> {
  const until = Date.now() + timeout;
  let value = await read();
  while (!check(value)) {
    if (Date.now() > until) throw new Error(`timed out waiting for ${what}; last value: ${JSON.stringify(value).slice(0, 2000)}`);
    await new Promise((r) => setTimeout(r, 400));
    value = await read();
  }
  return value;
}

/* ---------- setting up a recruiter ---------- */

export const TORONTO = "America/Toronto";

/** The same start and end: no quiet hours, so a send goes as soon as it's due. */
export const NO_QUIET = { from: "00:00", to: "00:00", tz: TORONTO };

/** "HH:MM" on a 24-hour clock in `tz`. */
export function clockIn(at: Date, tz = TORONTO): string {
  return new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(at);
}

/** Quiet hours from an hour ago to an hour from now in `tz`, so they cover now whatever the time. */
export function quietAroundNow(tz = TORONTO) {
  const now = Date.now();
  return { from: clockIn(new Date(now - 3600_000), tz), to: clockIn(new Date(now + 3600_000), tz), tz };
}

/** Changes the account's rules through PUT /api/settings, as Ground rules saves them. */
export async function changeRules(request: APIRequestContext, account: Token, change: (rules: Rules) => Rules): Promise<Rules> {
  const rules = change(await apiGet<Rules>(request, account, "/api/settings"));
  await apiSend(request, account, "PUT", "/api/settings", rules);
  return rules;
}

/** How the fake People Data Labs answers this account's searches (api/app/providers/fake_people.py). */
export type PeopleSearchMode = "off" | "on" | "refused" | "unreachable" | "empty" | "slow";

/** Turns people search on for the account, through the dev route that switches the fake PDL. */
export async function turnOnPeopleSearch(request: APIRequestContext, account: Token, mode: PeopleSearchMode = "on"): Promise<void> {
  await apiSend(request, account, "PUT", "/api/dev/people-search", { mode });
}

/** Connects Gmail through the real start and callback routes, with the fake Gmail's `code`. */
export async function connectGmail(request: APIRequestContext, account: Token, code = "fake-gmail-ok"): Promise<void> {
  const { url } = await apiGet<{ url: string }>(request, account, "/api/connections/gmail/start");
  const state = new URL(url).searchParams.get("state");
  const outcome = await apiSend<{ outcome: string }>(request, account, "POST", "/api/connections/gmail/callback", { code, state });
  expect(outcome.outcome).toBe("connected");
}

export type SearchSetup = {
  autonomy?: Autonomy;
  target?: number;
  /** The search's sequence; by default the intro alone, so nothing follows on its own. */
  sequence?: { day: number; channel: "email" | "linkedin"; label: string }[];
  answers?: Rules["answers"];
  line?: number;
  quiet?: { from: string; to: string; tz: string };
  dailyLimit?: number;
  /** The search's provider credit allowance. */
  credits?: number;
};

export const INTRO_ONLY = [{ day: 0, channel: "email" as const, label: "Intro" }];
export const INTRO_AND_FOLLOW_UP = [
  { day: 0, channel: "email" as const, label: "Intro" },
  { day: 3, channel: "email" as const, label: "Follow-up" },
];

/** A drafting-stage recruiter (one search with its plan drafted) who can source and send: a
    People Data Labs key, Gmail connected, quiet hours off, and the search's own rules. The
    search isn't started. */
export async function readyRecruiter(request: APIRequestContext, setup: SearchSetup = {}): Promise<{ account: SeededAccount; search: SearchSummary }> {
  const account = await newAccount(request, "drafting", { brief: false });
  await turnOnPeopleSearch(request, account);
  await connectGmail(request, account);
  await changeRules(request, account, (r) => ({
    ...r,
    quiet_hours: setup.quiet ?? NO_QUIET,
    daily_limit: setup.dailyLimit ?? r.daily_limit,
  }));
  const [search] = await apiGet<SearchSummary[]>(request, account, "/api/searches");
  if (!search) throw new Error("the drafting account has no search");
  await apiSend(request, account, "PATCH", `/api/searches/${search.id}`, {
    rules: {
      autonomy: setup.autonomy ?? "intros",
      target: setup.target ?? 5,
      sequence: setup.sequence ?? INTRO_ONLY,
      ...(setup.answers ? { answers: setup.answers } : {}),
      ...(setup.credits !== undefined ? { credits: setup.credits } : {}),
    },
  });
  if (setup.line !== undefined) await apiSend(request, account, "PUT", `/api/searches/${search.id}/brief/line`, { value: setup.line });
  return { account, search };
}

/** Starts the search through POST /api/searches/{id}/start, as the plan card's Start does. */
export async function startSearch(request: APIRequestContext, account: Token, searchId: string): Promise<void> {
  await apiSend(request, account, "POST", `/api/searches/${searchId}/start`);
}

export async function searchOf(request: APIRequestContext, account: Token, searchId: string): Promise<SearchOut> {
  return apiGet<SearchOut>(request, account, `/api/searches/${searchId}`);
}

/* ---------- decisions, people and messages ---------- */

/** Open decisions, in Needs you's order, optionally of one kind or one search. */
export async function openDecisions(request: APIRequestContext, account: Token, filter: { kind?: Decision["kind"]; search?: string } = {}): Promise<Decision[]> {
  const query = new URLSearchParams({ status: "open" });
  if (filter.kind) query.set("kind", filter.kind);
  if (filter.search) query.set("search", filter.search);
  return (await apiGet<{ decisions: Decision[] }>(request, account, `/api/decisions?${query}`)).decisions;
}

/** Waits for at least `count` open decisions of `kind`. */
export async function waitForDecisions(request: APIRequestContext, account: Token, kind: Decision["kind"], count = 1, filter: { search?: string; candidate?: string } = {}, timeout = 45_000): Promise<Decision[]> {
  const matches = (all: Decision[]) => all.filter((d) => !filter.candidate || d.candidate_id === filter.candidate);
  return matches(
    await eventually(
      () => openDecisions(request, account, { kind, search: filter.search }),
      (all) => matches(all).length >= count,
      timeout,
      `${count} open ${kind} decision(s)`,
    ),
  );
}

/** Answers a decision through POST /api/decisions/{id}/resolve, as its card's button does. */
export async function resolve(request: APIRequestContext, account: Token, decisionId: string, answer: string, args: Record<string, unknown> = {}): Promise<void> {
  await apiSend(request, account, "POST", `/api/decisions/${decisionId}/resolve`, { answer, args });
}

/** The people in a search (or everyone), newest first. */
export async function peopleIn(request: APIRequestContext, account: Token, searchId?: string): Promise<PeopleRow[]> {
  const query = new URLSearchParams({ limit: "100" });
  if (searchId) query.set("search", searchId);
  return (await apiGet<{ people: PeopleRow[] }>(request, account, `/api/people?${query}`)).people;
}

/** One candidate's row, by candidate id. */
export async function candidateRow(request: APIRequestContext, account: Token, searchId: string, candidateId: string): Promise<PeopleRow> {
  const row = (await peopleIn(request, account, searchId)).find((r) => r.candidate_id === candidateId);
  if (!row) throw new Error(`no candidate ${candidateId} in ${searchId}`);
  return row;
}

/** Waits until the candidate's row passes `check` (their stage, next step, pause...). */
export async function waitForCandidate(request: APIRequestContext, account: Token, searchId: string, candidateId: string, check: (row: PeopleRow) => boolean, timeout = 45_000, what = "the candidate"): Promise<PeopleRow> {
  return eventually(() => candidateRow(request, account, searchId, candidateId), check, timeout, what);
}

/** A candidate's email and LinkedIn messages, oldest first. */
export async function messagesOf(request: APIRequestContext, account: Token, candidateId: string): Promise<MessageOut[]> {
  return (await apiGet<{ messages: MessageOut[] }>(request, account, `/api/messages?candidate=${encodeURIComponent(candidateId)}`)).messages;
}

export type OutboxRow = { message_id: string; candidate_id: string; to: string; sender: string; subject: string; text: string; unsubscribe_url: string };

/** What the fake Gmail sent for the account, newest first (GET /api/dev/outbox). */
export async function outboxOf(request: APIRequestContext, account: Token): Promise<OutboxRow[]> {
  return apiGet<OutboxRow[]>(request, account, "/api/dev/outbox");
}

/** The emails sent to one candidate. */
export async function sentTo(request: APIRequestContext, account: Token, candidateId: string): Promise<OutboxRow[]> {
  return (await outboxOf(request, account)).filter((o) => o.candidate_id === candidateId);
}

/** Waits until `count` emails have gone to the candidate. Newest first, like the outbox. */
export async function waitForSent(request: APIRequestContext, account: Token, candidateId: string, count = 1, timeout = 45_000): Promise<OutboxRow[]> {
  return eventually(() => sentTo(request, account, candidateId), (rows) => rows.length >= count, timeout, `${count} email(s) sent`);
}

/** A search's thread, oldest first. */
export async function turnsOf(request: APIRequestContext, account: Token, searchId: string | null): Promise<TurnOut[]> {
  const query = searchId ? `search=${encodeURIComponent(searchId)}` : "today=1";
  return (await apiGet<{ turns: TurnOut[] }>(request, account, `/api/turns?${query}`)).turns;
}

/** Activity rows, newest first, optionally for one candidate. */
export async function activityOf(request: APIRequestContext, account: Token, candidateId?: string): Promise<ActivityEntry[]> {
  const query = candidateId ? `?candidate=${encodeURIComponent(candidateId)}` : "";
  return (await apiGet<{ entries: ActivityEntry[] }>(request, account, `/api/activity${query}`)).entries;
}

export type InboxKind = "reply" | "auto_reply" | "bounce" | "complaint" | "unrelated";

/** Has the fake Gmail deliver a message into the recruiter's mailbox about the last email sent
    to the candidate (POST /api/dev/gmail/inbox), and reads the mailbox as the mailbox workflow
    does. The candidate's workflow then reads the reply. */
export async function deliver(request: APIRequestContext, account: Token, candidateId: string, body: string, kind: InboxKind = "reply"): Promise<void> {
  await apiSend(request, account, "POST", "/api/dev/gmail/inbox", { kind, candidate_id: candidateId, body });
}

/** Runs the recruiter's DayWorkflow now, as its schedule does at `brief_at`. */
export async function runDay(request: APIRequestContext, account: Token): Promise<void> {
  await apiSend(request, account, "POST", "/api/dev/day");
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

/* ---------- getting people into the pipeline ---------- */

/** Starts the search and waits for the first sourcing round's person decisions. A round that
    proposes nine people takes about 35 seconds locally and longer on CI's runners, so the wait
    is two minutes; it returns as soon as they're there. */
export async function sourced(request: APIRequestContext, account: Token, searchId: string, count = 1): Promise<Decision[]> {
  await startSearch(request, account, searchId);
  return waitForDecisions(request, account, "person", count, { search: searchId }, 120_000);
}

export type Contacted = { account: SeededAccount; search: SearchSummary; candidateId: string; name: string; personId: string };

/** A recruiter whose search has one person approved and their intro sent through the fake
    Gmail: the search is started, the first person proposed is approved, and their intro is
    approved (under "Approve intros") and sent after the grace period. */
export async function contactedCandidate(request: APIRequestContext, setup: SearchSetup = {}): Promise<Contacted> {
  const { account, search } = await readyRecruiter(request, { autonomy: "intros", ...setup });
  const [person] = await sourced(request, account, search.id);
  if (!person?.candidate_id || !person.person_id) throw new Error("the first round proposed no one");
  await resolve(request, account, person.id, "approve");
  const [intro] = await waitForDecisions(request, account, "message", 1, { candidate: person.candidate_id });
  await resolve(request, account, intro!.id, "approve");
  await waitForSent(request, account, person.candidate_id);
  await waitForCandidate(request, account, search.id, person.candidate_id, (r) => r.stage === "contacted", 30_000, "stage contacted");
  return { account, search, candidateId: person.candidate_id, name: person.person_name, personId: person.person_id };
}

/* ---------- on the page ---------- */

/** The signed-in sidebar. */
/** The search's details (status line, pipeline strip, view switch, autonomy, Pause and Close)
    are in the menu under the title chip in the top bar. Opens it if it's closed. */
export async function openSearchMenu(page: Page): Promise<Locator> {
  const menu = page.getByRole("dialog", { name: "About this search" });
  if (!(await menu.isVisible())) await page.getByTitle("About this search").click();
  await expect(menu).toBeVisible();
  return menu;
}

/** Closes the search menu with Escape, so the page under it takes clicks again. */
export async function closeSearchMenu(page: Page): Promise<void> {
  const menu = page.getByRole("dialog", { name: "About this search" });
  if (await menu.isVisible()) await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
}

/** Checks the status line in the search menu, then closes the menu. */
export async function expectStatus(page: Page, text: RegExp, options?: { timeout?: number }): Promise<void> {
  const menu = await openSearchMenu(page);
  await expect(menu.getByTestId("status-line")).toHaveText(text, options);
  await closeSearchMenu(page);
}

/** Sets the search's own autonomy level from the search menu. */
export async function setSearchAutonomy(page: Page, autonomy: string): Promise<void> {
  const menu = await openSearchMenu(page);
  await menu.getByLabel("Autonomy for this search").selectOption(autonomy);
  await closeSearchMenu(page);
}

export function sidebar(page: Page) {
  return page.getByRole("complementary", { name: "Sidebar" });
}

/** The conversation's log. */
export function thread(page: Page) {
  return page.getByRole("log", { name: "Conversation" });
}

/** Parley's turns in the thread: replies to the recruiter, or updates it posted on its own. */
export function parleyTurns(page: Page, kind: "message" | "update" = "message") {
  return thread(page).getByRole("article", { name: kind === "update" ? "Parley, update" : "Parley", exact: true });
}

/** A plan card by its title. */
export function planCard(page: Page, title: string) {
  return page.getByRole("region", { name: `Plan: ${title}`, exact: true });
}

/** A person card by name. */
export function personCard(scope: Page | Locator, name: string) {
  return scope.getByRole("region", { name: `Candidate: ${name}`, exact: true });
}

/** A draft card by the person it's to ("Intro email to Priya Natarajan"). */
export function draftCard(scope: Page | Locator, name: string) {
  return scope.getByRole("region", { name: new RegExp(`to ${name}$`) }).and(scope.locator('[data-card="draft"]'));
}

/** A reply card by the person who replied. */
export function replyCard(scope: Page | Locator, name: string) {
  return scope.getByRole("region", { name: `${name} replied`, exact: true });
}

/** A suggestion (proposal) card. */
export function proposalCards(scope: Page | Locator) {
  return scope.getByRole("region", { name: "Suggestion from Parley", exact: true });
}

/** The person sheet. */
export function personSheet(page: Page) {
  return page.getByRole("dialog", { name: "Person" });
}

/** The Needs you review items, in order. */
export function reviewItems(page: Page) {
  return page.locator("[data-review-item]");
}

/** Types `text` into the composer labelled `label` and sends it with Enter, once Send is enabled
    (the composer ignores Enter while Parley is still answering). */
export async function send(page: Page, text: string, label = "Message Parley"): Promise<void> {
  const box = page.getByLabel(label);
  await box.fill(text);
  await expect(page.getByRole("button", { name: "Send", exact: true })).toBeEnabled();
  await box.press("Enter");
}

/** Waits for Parley to finish answering: the composer takes files again once the reply is done. */
export async function replied(page: Page): Promise<void> {
  await expect(page.getByRole("button", { name: "Attach a file" })).toBeEnabled({ timeout: 30_000 });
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

/** The search the drafting demo account starts with (api/app/demo.py). */
