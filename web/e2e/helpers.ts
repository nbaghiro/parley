/* Shared helpers for the end-to-end specs. They run against the real stack (scripts/e2e.sh):
   Postgres, the Temporal dev server, the API on :8033 with the dev issuer and the Temporal
   worker, with FakeLLM, fake providers and TIME_SCALE so a sequence day lasts six seconds. The
   web app runs with VITE_AUTH_PROVIDER=dev. Nothing here fakes the API.

   Specs that change data sign in as an account of their own, created at a demo stage with
   POST /api/dev/accounts, so specs can run in parallel without seeing each other's rows. Setup a
   spec isn't about (connecting Gmail, adding a key, approving the people before the step under
   test) sends the requests the page's buttons send, POST /api/act with the card's verb and key
   for a card button, so the workflows see real changes. */

import { createHash, randomUUID } from "node:crypto";
import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";

import {
    test as base,
    expect,
    type APIRequestContext,
    type Locator,
    type Page,
} from "@playwright/test";
import createClient, { type Client } from "openapi-fetch";

import type { components, paths } from "../src/lib/api/schema";
import { must } from "../src/test/helpers";

const API_URL = process.env.E2E_API_URL ?? "http://localhost:8033";

/* Every spec takes `test` from here. With E2E_WEB_COVERAGE set (scripts/e2e.sh sets it under
   E2E_COVERAGE), each page a test opens records Chromium's coverage of the app's modules under
   /src, for scripts/coverage.mjs to add to Vitest's. Chromium drops a document's counts with
   it, so they're taken as each navigation starts and again when the test ends; a document
   replaced faster than that loses its counts, which can only undercount.
   The restart project kills the worker mid-test, so as with the API's measurement it doesn't
   count. */
const WEB_COVERAGE = process.env.E2E_WEB_COVERAGE ?? "";
const COUNTED_PROJECTS = new Set(["chromium", "neon"]);
const savedSources = new Set<string>();
const recording = new WeakMap<Page, Promise<() => Promise<SavedScript[]>>>();

interface SavedScript {
    url: string;
    hash: string;
    functions: unknown[];
}

export const test = base.extend({
    context: async ({ context }, run, testInfo) => {
        if (!WEB_COVERAGE || !COUNTED_PROJECTS.has(testInfo.project.name)) {
            await run(context);
            return;
        }
        const pages: Page[] = [];
        context.on("page", (page) => {
            pages.push(page);
            recording.set(
                page,
                recordCoverage(page).catch(() => () => Promise.resolve([])),
            );
        });
        await run(context);
        const scripts = await Promise.all(
            pages.map(async (page) => (await recording.get(page))?.() ?? []),
        );
        if (scripts.flat().length > 0)
            await writeFile(
                join(WEB_COVERAGE, `${randomUUID()}.json`),
                JSON.stringify(scripts.flat()),
            );
    },
    page: async ({ page }, run) => {
        await recording.get(page);
        await run(page);
    },
});

export { expect };

function ownModule(url: string): string | undefined {
    const path = url.startsWith("http") ? new URL(url).pathname : "";
    return /^\/src\/.*\.tsx?$/.test(path) ? path : undefined;
}

/** Starts Chromium's precise coverage on the page and returns what finishes it. */
async function recordCoverage(page: Page): Promise<() => Promise<SavedScript[]>> {
    const session = await page.context().newCDPSession(page);
    const hashes = new Map<string, Promise<string | undefined>>();
    const counted: SavedScript[] = [];
    session.on("Debugger.paused", () => {
        void session.send("Debugger.resume").catch(() => undefined);
    });
    session.on("Debugger.scriptParsed", ({ scriptId, url }) => {
        if (ownModule(url) === undefined) return;
        hashes.set(
            scriptId,
            session.send("Debugger.getScriptSource", { scriptId }).then(
                ({ scriptSource }) => saveSource(scriptSource),
                () => undefined,
            ),
        );
    });
    let taking = Promise.resolve();
    const take = () => {
        taking = taking
            .then(async () => {
                const { result } = await session.send("Profiler.takePreciseCoverage");
                for (const { scriptId, url, functions } of result) {
                    const path = ownModule(url);
                    const hash = await hashes.get(scriptId);
                    if (path !== undefined && hash !== undefined)
                        counted.push({ url: path, hash, functions });
                }
            })
            .catch(() => undefined);
        return taking;
    };
    page.on("request", (request) => {
        if (request.isNavigationRequest() && request.frame() === page.mainFrame()) void take();
    });
    await session.send("Profiler.enable");
    await session.send("Profiler.startPreciseCoverage", { callCount: true, detailed: true });
    await session.send("Debugger.enable");
    await session.send("Debugger.setSkipAllPauses", { skip: true });
    return async () => {
        if (!page.isClosed()) await take();
        return counted;
    };
}

/** Saves a module's source once, by its hash, and returns the hash. */
async function saveSource(source: string): Promise<string> {
    const hash = createHash("sha256").update(source).digest("hex");
    if (!savedSources.has(hash)) {
        savedSources.add(hash);
        await mkdir(join(WEB_COVERAGE, "sources"), { recursive: true });
        await writeFile(join(WEB_COVERAGE, "sources", `${hash}.js`), source);
    }
    return hash;
}

export type Schemas = components["schemas"];
type Stage = Schemas["DemoAccount"]["key"];
type DemoAccount = Schemas["DemoAccount"];
export type SeededAccount = Schemas["SeededAccount"];
type SearchSummary = Schemas["SearchSummary"];
export type Decision = Schemas["DecisionOut"];
export type PeopleRow = Schemas["PeopleRow"];
type Rules = Schemas["Rules"];
export type PersonDetail = Schemas["PersonDetail"];
export type InboxKind = Schemas["InboxRequest"]["kind"];
type PeopleSearchMode = Schemas["PeopleSearchMode"]["mode"];
type Autonomy = Rules["autonomy"];
type Answer = Schemas["ResolveMany"]["answer"];
type CardOut = paths["/api/act"]["post"]["responses"][200]["content"]["application/json"];
export type GmailSent = Schemas["GmailSent"];
interface Token {
    token: string;
}

/** The app's typed client (paths and shapes from src/lib/api/schema.d.ts) on the real API, with
    the account's token when there is one. Requests go through Playwright's request context, so
    its cookies and traces work as for a request the spec makes itself. */
export function apiAs(request: APIRequestContext, account?: Token): Client<paths> {
    return createClient<paths>({
        baseUrl: API_URL,
        headers: account ? { Authorization: `Bearer ${account.token}` } : {},
        fetch: (input) => through(request, input),
    });
}

async function through(request: APIRequestContext, input: Request): Promise<Response> {
    const data = input.body ? Buffer.from(await input.arrayBuffer()) : undefined;
    const answer = await request.fetch(input.url, {
        method: input.method,
        headers: Object.fromEntries(input.headers),
        data,
    });
    const status = answer.status();
    const response = new Response(
        [204, 205, 304].includes(status) ? null : new Uint8Array(await answer.body()),
        {
            status,
            headers: answer
                .headersArray()
                .map(({ name, value }): [string, string] => [name, value]),
        },
    );
    // A constructed Response has no URL; ok() names the route when a call fails.
    Object.defineProperty(response, "url", { value: `${input.method} ${input.url}` });
    return response;
}

interface Outcome<T> {
    data?: T;
    error?: unknown;
    response: Response;
}

/** The body of a call that has to succeed. */
export async function ok<T>(call: Promise<Outcome<T>>): Promise<T> {
    const { data, response } = await succeeded(call);
    return must(data, `a body from ${response.url}`);
}

/** Waits for a call that has to succeed and answers with no body worth reading. */
export async function succeeds(call: Promise<Outcome<unknown>>): Promise<void> {
    await succeeded(call);
}

async function succeeded<T>(call: Promise<Outcome<T>>): Promise<Outcome<T>> {
    const outcome = await call;
    expect(
        outcome.response.ok,
        `${outcome.response.url}: ${String(outcome.response.status)} ${JSON.stringify(outcome.error)}`,
    ).toBe(true);
    return outcome;
}

/** A JSON body the typed client didn't read (the page's own request or response), checked to be
    an object. */
export function jsonObject(value: unknown): object {
    if (value === null || typeof value !== "object" || Array.isArray(value))
        throw new Error(`expected a JSON object, got ${JSON.stringify(value)}`);
    return value;
}

/** A string field of such a body, checked at run time. */
export function stringIn(value: unknown, key: string): string {
    const field: unknown = Reflect.get(jsonObject(value), key);
    if (typeof field !== "string")
        throw new Error(`expected a string "${key}" in ${JSON.stringify(value)}`);
    return field;
}

/** The key the dev adapter keeps its session under (src/lib/auth/dev.ts). */
export const DEV_SESSION_KEY = "parley.dev.session";

export const MARKETING_HEADING = "Agentic recruiting, under your rules.";

/** The demo accounts `make seed` created, as the API lists them. */
export async function demoAccounts(request: APIRequestContext): Promise<DemoAccount[]> {
    const { data, response } = await apiAs(request).GET("/api/dev/accounts");
    expect(response.ok, "the e2e API must run with AUTH_DEV_ISSUER=true").toBe(true);
    return must(data);
}

/** The searches an account owns, read from the real API with a token from the dev issuer. */
export async function searchesOf(
    request: APIRequestContext,
    account: { email: string; name: string },
): Promise<SearchSummary[]> {
    const minted = await ok(
        apiAs(request).POST("/api/dev/token", {
            body: { email: account.email, name: account.name, verified: true },
        }),
    );
    return ok(apiAs(request, minted).GET("/api/searches"));
}

/** A new recruiter at a demo stage, with rows of its own and a token for it. With
    `brief: false` it has no seeded morning brief, so the day's run writes today's. */
export async function newAccount(
    request: APIRequestContext,
    stage: Stage,
    options: { brief?: boolean } = {},
): Promise<SeededAccount> {
    const { data, error, response } = await apiAs(request).POST("/api/dev/accounts", {
        body: { stage, brief: options.brief ?? true },
    });
    expect(response.status, JSON.stringify(error)).toBe(201);
    return must(data);
}

/** Opens `path` already signed in as the account, the way the dev adapter remembers a session. */
export async function openAs(
    page: Page,
    account: { email: string; name: string; token: string },
    path = "/",
): Promise<void> {
    await page.goto("/signin");
    await page.evaluate(
        ([key, value]) => {
            window.localStorage.setItem(key, value);
        },
        [
            DEV_SESSION_KEY,
            JSON.stringify({ email: account.email, name: account.name, token: account.token }),
        ] as const,
    );
    await page.goto(path);
}

/** A seeded account at `stage`, signed in, on `path`. */
export async function signedInAt(
    page: Page,
    request: APIRequestContext,
    stage: Stage,
    path = "/",
): Promise<SeededAccount> {
    const account = await newAccount(request, stage);
    await openAs(page, account, path);
    return account;
}

export function firstName(name: string): string {
    return name.trim().split(/\s+/)[0] ?? name;
}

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
    await page.evaluate(() => {
        if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    });
    await page.keyboard.type("demo");
    await expect(page.getByRole("heading", { name: "Demo accounts" })).toBeVisible();
}

/** Signs up through the production screens on the dev adapter: name, address and any password,
    then any code. */
export async function signUpWithCode(
    page: Page,
    account: { name: string; email: string },
): Promise<void> {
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
            if (!localStorage.getItem("parley.theme"))
                localStorage.setItem("parley.theme", "system");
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

/** Polls `read` until `check` passes, for work the worker does in the background. */
export async function eventually<T>(
    read: () => Promise<T>,
    check: (value: T) => boolean,
    timeout = 30_000,
    what = "the stack",
): Promise<T> {
    const until = Date.now() + timeout;
    let value = await read();
    while (!check(value)) {
        if (Date.now() > until)
            throw new Error(
                `timed out waiting for ${what}; last value: ${JSON.stringify(value).slice(0, 2000)}`,
            );
        await new Promise((r) => setTimeout(r, 400));
        value = await read();
    }
    return value;
}

/** Polls `read` until the time `until` (ms since the epoch), failing as soon as `check` stops
    passing: for what mustn't happen before a deadline the stack itself sets, such as a step's day. */
export async function holds<T>(
    read: () => Promise<T>,
    check: (value: T) => boolean,
    until: number,
    what: string,
): Promise<void> {
    for (;;) {
        const value = await read();
        if (!check(value))
            throw new Error(
                `${what} stopped holding; last value: ${JSON.stringify(value).slice(0, 2000)}`,
            );
        if (Date.now() >= until) return;
        await new Promise((r) => setTimeout(r, 400));
    }
}

/** Whether the candidate's workflow is done with them: nothing more will be sent. */
export function finished(row: PeopleRow): boolean {
    return row.next_step?.kind === "none";
}

/** Whether the candidate's workflow waits on the recruiter (a decision), so nothing sends. */
export function waitsOnRecruiter(row: PeopleRow): boolean {
    return row.next_step?.kind === "wait_you";
}

/** Whether an approved send is held until well after now (quiet hours, the daily limit). */
export function heldForLater(row: PeopleRow): boolean {
    const at = row.next_step?.kind === "send" ? row.next_step.at : null;
    return at !== null && Date.parse(at) > Date.now() + 10 * 60_000;
}

const TORONTO = "America/Toronto";

/** The same start and end: no quiet hours, so a send goes as soon as it's due. */
export const NO_QUIET = { from: "00:00", to: "00:00", tz: TORONTO };

/** "HH:MM" on a 24-hour clock in `tz`. */
function clockIn(at: Date, tz = TORONTO): string {
    return new Intl.DateTimeFormat("en-GB", {
        timeZone: tz,
        hour: "2-digit",
        minute: "2-digit",
        hourCycle: "h23",
    }).format(at);
}

/** Quiet hours from an hour ago to an hour from now in `tz`, so they cover now whatever the time. */
export function quietAroundNow(tz = TORONTO) {
    const now = Date.now();
    return {
        from: clockIn(new Date(now - 3600_000), tz),
        to: clockIn(new Date(now + 3600_000), tz),
        tz,
    };
}

/** Quiet hours from an hour ago until the minute boundary one to two minutes from now in `tz`,
    so a send they hold goes within the test. */
export function quietEndingSoon(tz = TORONTO) {
    const now = Date.now();
    return {
        from: clockIn(new Date(now - 3600_000), tz),
        to: clockIn(new Date(now + 120_000), tz),
        tz,
    };
}

/** Changes the account's rules through PUT /api/settings, as Ground rules saves them. */
export async function changeRules(
    request: APIRequestContext,
    account: Token,
    change: (rules: Rules) => Rules,
): Promise<Rules> {
    const rules = change(await ok(apiAs(request, account).GET("/api/settings")));
    await succeeds(apiAs(request, account).PUT("/api/settings", { body: rules }));
    return rules;
}

/** Turns people search on for the account, through the dev route that switches the fake PDL. */
export async function turnOnPeopleSearch(
    request: APIRequestContext,
    account: Token,
    mode: PeopleSearchMode = "on",
): Promise<void> {
    await succeeds(apiAs(request, account).PUT("/api/dev/people-search", { body: { mode } }));
}

/** Connects Gmail through the real start and callback routes, with the fake Gmail's `code`. */
export async function connectGmail(
    request: APIRequestContext,
    account: Token,
    code = "fake-gmail-ok",
): Promise<void> {
    const api = apiAs(request, account);
    const { url } = await ok(api.GET("/api/connections/gmail/start"));
    const state = new URL(url).searchParams.get("state");
    const outcome = await ok(
        api.POST("/api/connections/gmail/callback", {
            body: { code, state: must(state, "the consent URL's state"), error: "" },
        }),
    );
    expect(outcome.outcome).toBe("connected");
}

interface SearchSetup {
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
    /** The fake Gmail's consent code, for a mailbox that misbehaves ("fake-gmail-lost-answer"). */
    gmail?: string;
}

const INTRO_ONLY = [{ day: 0, channel: "email" as const, label: "Intro" }];
export const INTRO_AND_FOLLOW_UP = [
    { day: 0, channel: "email" as const, label: "Intro" },
    { day: 3, channel: "email" as const, label: "Follow-up" },
];

/** A drafting-stage recruiter (one search with its plan drafted) who can source and send: a
    People Data Labs key, Gmail connected, quiet hours off, and the search's own rules. The
    search isn't started. */
export async function readyRecruiter(
    request: APIRequestContext,
    setup: SearchSetup = {},
): Promise<{ account: SeededAccount; search: SearchSummary }> {
    const account = await newAccount(request, "drafting", { brief: false });
    await turnOnPeopleSearch(request, account);
    await connectGmail(request, account, setup.gmail);
    await changeRules(request, account, (r) => ({
        ...r,
        quiet_hours: setup.quiet ?? NO_QUIET,
        daily_limit: setup.dailyLimit ?? r.daily_limit,
    }));
    const api = apiAs(request, account);
    const [search] = await ok(api.GET("/api/searches"));
    if (!search) throw new Error("the drafting account has no search");
    await succeeds(
        api.PATCH("/api/searches/{search_id}", {
            params: { path: { search_id: search.id } },
            body: { rules: { autonomy: setup.autonomy ?? "intros" } },
        }),
    );
    const plan = planKey(search.id);
    const rules: Schemas["Act"]["args"] = {
        target: setup.target ?? 5,
        sequence: setup.sequence ?? INTRO_ONLY,
        ...(setup.answers ? { answers: setup.answers } : {}),
        ...(setup.credits !== undefined ? { credits: setup.credits } : {}),
    };
    for (const [key, value] of Object.entries(rules))
        await act(request, account, "set_rules", plan, { [key]: value });
    if (setup.line !== undefined)
        await act(request, account, "edit_section", plan, { section: "line", value: setup.line });
    return { account, search };
}

function planKey(searchId: string): string {
    return `plan:search:${searchId}`;
}

/** Runs a card action through POST /api/act, the request every card button sends (verb, the
    card's key and the editor's args), and answers the refreshed card. */
export async function act(
    request: APIRequestContext,
    account: Token,
    verb: string,
    key: string,
    args: Schemas["Act"]["args"] = {},
): Promise<CardOut> {
    return ok(apiAs(request, account).POST("/api/act", { body: { verb, ref: key, args } }));
}

/** Starts the search as the plan card's Start search button does. */
export async function startSearch(
    request: APIRequestContext,
    account: Token,
    searchId: string,
): Promise<void> {
    await act(request, account, "start", planKey(searchId));
}

export async function searchOf(
    request: APIRequestContext,
    account: Token,
    searchId: string,
): Promise<Schemas["SearchOut"]> {
    return ok(
        apiAs(request, account).GET("/api/searches/{search_id}", {
            params: { path: { search_id: searchId } },
        }),
    );
}

/** Open decisions, in Needs you's order, optionally of one kind or one search. */
export async function openDecisions(
    request: APIRequestContext,
    account: Token,
    filter: { kind?: Decision["kind"]; search?: string; limit?: number } = {},
): Promise<Decision[]> {
    const query = {
        status: "open" as const,
        ...(filter.limit ? { limit: filter.limit } : {}),
        ...(filter.kind ? { kind: filter.kind } : {}),
        ...(filter.search ? { search: filter.search } : {}),
    };
    return (await ok(apiAs(request, account).GET("/api/decisions", { params: { query } })))
        .decisions;
}

/** Waits for at least `count` open decisions of `kind`. */
export async function waitForDecisions(
    request: APIRequestContext,
    account: Token,
    kind: Decision["kind"],
    count = 1,
    filter: { search?: string; candidate?: string } = {},
    timeout = 45_000,
): Promise<Decision[]> {
    const matches = (all: Decision[]) =>
        all.filter((d) => !filter.candidate || d.candidate_id === filter.candidate);
    return matches(
        await eventually(
            () => openDecisions(request, account, { kind, search: filter.search }),
            (all) => matches(all).length >= count,
            timeout,
            `${String(count)} open ${kind} decision(s)`,
        ),
    );
}

/** The card action each answer runs (api/app/resolving.py VERBS): what the button on the
    decision's card sends. */
const VERB: Record<Answer, string> = {
    approve: "approve",
    skip: "skip",
    discard: "discard",
    mark_sent: "mark_sent",
    send: "send_answer",
    take_over: "take_over",
    not_now: "not_now",
    handled: "resolve",
    accept: "accept",
    dismiss: "dismiss",
    resume: "resume",
};

/** Answers an open decision by pressing its card's button: POST /api/act with the answer's verb
    on the card the decision shows as. */
export async function resolve(
    request: APIRequestContext,
    account: Token,
    decisionId: string,
    answer: Answer,
    args: Schemas["Act"]["args"] = {},
): Promise<void> {
    const decision = (await openDecisions(request, account, { limit: 200 })).find(
        (d) => d.id === decisionId,
    );
    if (!decision) throw new Error(`no open decision ${decisionId}`);
    await act(request, account, VERB[answer], decision.card_key, args);
}

/** The people in a search (or everyone), newest first. */
export async function peopleIn(
    request: APIRequestContext,
    account: Token,
    searchId?: string,
    stage?: PeopleRow["stage"],
): Promise<PeopleRow[]> {
    const query = {
        limit: 200,
        ...(searchId ? { search: searchId } : {}),
        ...(stage ? { stage: [stage] } : {}),
    };
    return (await ok(apiAs(request, account).GET("/api/people", { params: { query } }))).people;
}

/** One candidate's row, by candidate id. */
export async function candidateRow(
    request: APIRequestContext,
    account: Token,
    searchId: string,
    candidateId: string,
): Promise<PeopleRow> {
    const row = (await peopleIn(request, account, searchId)).find(
        (r) => r.candidate_id === candidateId,
    );
    if (!row) throw new Error(`no candidate ${candidateId} in ${searchId}`);
    return row;
}

/** Waits until the candidate's row passes `check` (their stage, next step, pause...). */
export async function waitForCandidate(
    request: APIRequestContext,
    account: Token,
    searchId: string,
    candidateId: string,
    check: (row: PeopleRow) => boolean,
    timeout = 45_000,
    what = "the candidate",
): Promise<PeopleRow> {
    return eventually(
        () => candidateRow(request, account, searchId, candidateId),
        check,
        timeout,
        what,
    );
}

/** A candidate's email and LinkedIn messages, oldest first, from the person sheet's timeline
    (GET /api/people/{id}/timeline) narrowed to this candidate's search. */
export async function messagesOf(
    request: APIRequestContext,
    account: Token,
    candidateId: string,
): Promise<Schemas["MessageOut"][]> {
    const row = (await peopleIn(request, account)).find((r) => r.candidate_id === candidateId);
    if (!row) throw new Error(`no candidate ${candidateId}`);
    const timeline = await ok(
        apiAs(request, account).GET("/api/people/{person_id}/timeline", {
            params: { path: { person_id: row.person_id } },
        }),
    );
    return timeline.map((t) => t.message).filter((m) => m.candidate_id === candidateId);
}

/** Everything the fake Gmail took from the account's mailbox, newest first, read from the
    messages Gmail stored (GET /api/dev/gmail/sent): emails to candidates and notes to the
    recruiter. */
export async function gmailSent(request: APIRequestContext, account: Token): Promise<GmailSent[]> {
    return ok(apiAs(request, account).GET("/api/dev/gmail/sent"));
}

/** The emails Gmail took for candidates (a Parley message is named in the Message-ID), newest
    first. */
export async function outboxOf(request: APIRequestContext, account: Token): Promise<GmailSent[]> {
    return (await gmailSent(request, account)).filter((o) => o.candidate_id !== null);
}

/** The emails Gmail took for one candidate. */
export async function sentTo(
    request: APIRequestContext,
    account: Token,
    candidateId: string,
): Promise<GmailSent[]> {
    return (await outboxOf(request, account)).filter((o) => o.candidate_id === candidateId);
}

/** Waits until Gmail has taken `count` emails for the candidate. Newest first. */
export async function waitForSent(
    request: APIRequestContext,
    account: Token,
    candidateId: string,
    count = 1,
    timeout = 45_000,
): Promise<GmailSent[]> {
    const sent = await eventually(
        () => sentTo(request, account, candidateId),
        (rows) => rows.length >= count,
        timeout,
        `${String(count)} email(s) sent`,
    );
    // Gmail has the email a moment before Parley records it as sent, and a reply can't be
    // delivered to a send Parley hasn't recorded yet.
    await eventually(
        () => messagesOf(request, account, candidateId),
        (messages) => messages.filter((m) => m.status === "sent").length >= count,
        timeout,
        `${String(count)} email(s) recorded as sent`,
    );
    return sent;
}

/** A search's thread, oldest first. */
export async function turnsOf(
    request: APIRequestContext,
    account: Token,
    searchId: string | null,
): Promise<Schemas["TurnOut"][]> {
    const query = searchId ? { search: searchId } : { today: true };
    return (await ok(apiAs(request, account).GET("/api/turns", { params: { query } }))).turns;
}

/** Activity rows, newest first, optionally for one candidate. */
export async function activityOf(
    request: APIRequestContext,
    account: Token,
    candidateId?: string,
): Promise<Schemas["ActivityEntry"][]> {
    const query = candidateId ? { candidate: candidateId } : {};
    return (await ok(apiAs(request, account).GET("/api/activity", { params: { query } }))).entries;
}

/** Has the fake Gmail deliver a message into the recruiter's mailbox about the last email sent
    to the candidate (POST /api/dev/gmail/inbox), and reads the mailbox straight away as the
    mailbox workflow does. The candidate's workflow then reads the reply. With `sync: false` the
    message only lands in the mailbox, for the worker's own poll to find. */
export async function deliver(
    request: APIRequestContext,
    account: Token,
    candidateId: string,
    body: string,
    kind: InboxKind = "reply",
    options: { sync?: boolean; thread?: boolean; headersOnly?: boolean } = {},
): Promise<Schemas["InboxDelivered"]> {
    return ok(
        apiAs(request, account).POST("/api/dev/gmail/inbox", {
            body: {
                kind,
                candidate_id: candidateId,
                body,
                sync: options.sync ?? true,
                thread: options.thread ?? true,
                headers_only: options.headersOnly ?? false,
            },
        }),
    );
}

/** Answered decisions, most recently answered first, optionally of one kind. */
export async function resolvedDecisions(
    request: APIRequestContext,
    account: Token,
    kind?: Decision["kind"],
): Promise<Decision[]> {
    const query = { status: "resolved" as const, ...(kind ? { kind } : {}) };
    return (await ok(apiAs(request, account).GET("/api/decisions", { params: { query } })))
        .decisions;
}

/** Kills the Temporal worker outright, as a crash or a lost machine would, and waits for
    scripts/e2e.sh to start it again (it keeps the running worker's process id in .e2e/worker.pid). */
export async function killWorker(): Promise<void> {
    const before = await workerPid();
    process.kill(before, "SIGKILL");
    await workerAfter(before);
}

/** Kills the worker and keeps it down: scripts/e2e.sh doesn't start it again while
    .e2e/worker.hold exists. `startWorker` ends the outage. */
export async function stopWorker(): Promise<void> {
    await writeFile(workerHold(), "");
    const pid = await workerPid();
    process.kill(pid, "SIGKILL");
    await eventually(
        () => Promise.resolve(alive(pid)),
        (up) => !up,
        20_000,
        "the worker stopped",
    );
}

/** Ends the outage `stopWorker` began, if there is one, and waits for scripts/e2e.sh to start
    the worker. */
export async function startWorker(): Promise<void> {
    const before = await workerPid();
    try {
        await rm(workerHold());
    } catch {
        return;
    }
    await workerAfter(before);
}

/** Makes every start and signal the API sends to the account's workflows fail as an unreachable
    Temporal would (after hanging for 30 seconds, with `slow`), or reachable again
    (PUT /api/dev/temporal). Set reachable, it answers what was refused meanwhile: workflow types
    for starts, names for signals. */
export async function temporalReachable(
    request: APIRequestContext,
    account: Token,
    reachable: boolean,
    slow = false,
): Promise<string[]> {
    return (
        await ok(apiAs(request, account).PUT("/api/dev/temporal", { body: { reachable, slow } }))
    ).refused;
}

function workerHold(): string {
    return must(process.env.E2E_WORKER_HOLD, "E2E_WORKER_HOLD from scripts/e2e.sh");
}

async function workerPid(): Promise<number> {
    const file = must(process.env.E2E_WORKER_PID, "E2E_WORKER_PID from scripts/e2e.sh");
    return Number((await readFile(file, "utf8")).trim());
}

async function workerAfter(before: number): Promise<void> {
    await eventually(
        workerPid,
        (pid) => pid !== before && alive(pid),
        20_000,
        "the worker started again",
    );
}

function alive(pid: number): boolean {
    try {
        process.kill(pid, 0);
        return true;
    } catch {
        return false;
    }
}

/** Runs the recruiter's DayWorkflow now, as its schedule does at `brief_at`. */
export async function runDay(request: APIRequestContext, account: Token): Promise<void> {
    await succeeds(apiAs(request, account).POST("/api/dev/day"));
}

/** Makes the fake consent screen come back with something other than a good grant: `change`
    edits the consent URL the real start route answers (the fake Gmail reads the code, see
    api/app/providers/fake_outreach.py), and the real callback answers it. */
export async function consentWith(page: Page, change: (url: URL) => void): Promise<void> {
    await page.route("**/api/connections/gmail/start**", async (route) => {
        const response = await route.fetch();
        const body: unknown = await response.json();
        const url = new URL(stringIn(body, "url"));
        change(url);
        await route.fulfill({ response, json: { ...jsonObject(body), url: url.toString() } });
    });
}

/** Sets the fake Gmail's code in the consent URL ("fake-gmail-revoked", "fake-gmail-bad", ...). */
export function withCode(code: string): (url: URL) => void {
    return (url) => {
        url.searchParams.set("code", code);
    };
}

/** Starts the search and waits for the first sourcing round's person decisions. A round that
    proposes nine people takes about 35 seconds locally and longer on CI's runners, so the wait
    is two minutes; it returns as soon as they're there. */
export async function sourced(
    request: APIRequestContext,
    account: Token,
    searchId: string,
    count = 1,
): Promise<Decision[]> {
    await startSearch(request, account, searchId);
    return waitForDecisions(request, account, "person", count, { search: searchId }, 120_000);
}

export interface Contacted {
    account: SeededAccount;
    search: SearchSummary;
    candidateId: string;
    name: string;
    personId: string;
}

/** A recruiter whose search has one person approved and their intro sent through the fake
    Gmail: the search is started, the first person proposed is approved, and their intro is
    approved (under "Approve intros") and sent after the grace period. */
export async function contactedCandidate(
    request: APIRequestContext,
    setup: SearchSetup = {},
): Promise<Contacted> {
    const { account, search } = await readyRecruiter(request, { autonomy: "intros", ...setup });
    const [person] = await sourced(request, account, search.id);
    if (!person?.candidate_id || !person.person_id)
        throw new Error("the first round proposed no one");
    await resolve(request, account, person.id, "approve");
    const [intro] = await waitForDecisions(request, account, "message", 1, {
        candidate: person.candidate_id,
    });
    await resolve(request, account, must(intro).id, "approve");
    await waitForSent(request, account, person.candidate_id);
    await waitForCandidate(
        request,
        account,
        search.id,
        person.candidate_id,
        (r) => r.stage === "contacted",
        30_000,
        "stage contacted",
    );
    return {
        account,
        search,
        candidateId: person.candidate_id,
        name: person.person_name,
        personId: person.person_id,
    };
}

/** A second person in the same search as `c`, approved and their intro sent the same way. */
export async function anotherContacted(
    request: APIRequestContext,
    c: Contacted,
): Promise<{ candidateId: string; name: string }> {
    const [other] = await waitForDecisions(request, c.account, "person", 1, {
        search: c.search.id,
    });
    const candidateId = must(other?.candidate_id, "a second person proposed");
    await resolve(request, c.account, must(other).id, "approve");
    const [intro] = await waitForDecisions(request, c.account, "message", 1, {
        candidate: candidateId,
    });
    await resolve(request, c.account, must(intro).id, "approve");
    await waitForSent(request, c.account, candidateId);
    return { candidateId, name: must(other).person_name };
}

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
export async function expectStatus(
    page: Page,
    text: RegExp,
    options?: { timeout?: number },
): Promise<void> {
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

export function thread(page: Page) {
    return page.getByRole("log", { name: "Conversation" });
}

/** Parley's turns in the thread: replies to the recruiter, or updates it posted on its own. */
export function parleyTurns(page: Page, kind: "message" | "update" = "message") {
    return thread(page).getByRole("article", {
        name: kind === "update" ? "Parley, update" : "Parley",
        exact: true,
    });
}

export function planCard(page: Page, title: string) {
    return page.getByRole("region", { name: `Plan: ${title}`, exact: true });
}

/** Ends quiet hours as the recruiter does, on Ground rules: the same start and end mean none. */
export async function endQuietHours(page: Page): Promise<void> {
    await page.goto("/rules");
    await page.getByLabel("Don't send between").fill("00:00");
    await page.getByLabel("and", { exact: true }).fill("00:00");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }),
    ).toBeVisible();
    await expect(page.getByTestId("quiet-now")).toContainText("It isn't quiet hours now.");
}

/** A people card in the thread by its title ("1 new person"), or every people card. Approving
    retitles a card, so after that find it by its kind. */
export function peopleCard(page: Page, title?: string) {
    return title
        ? page.getByRole("region", { name: title, exact: true })
        : page.locator('[data-card="people"]');
}

export function peopleRows(card: Locator) {
    return card.locator("li[data-row]");
}

/** A row on a people card, by the person's name. */
export function peopleRow(card: Locator, name: string) {
    return peopleRows(card).filter({ has: card.page().getByRole("button", { name, exact: true }) });
}

/** Nothing on the page is wider than the viewport, so it doesn't scroll sideways on a phone. */
export async function expectNoSideScroll(page: Page): Promise<void> {
    const width = await page.evaluate(() =>
        Math.max(document.documentElement.scrollWidth, document.body.scrollWidth),
    );
    expect(width).toBeLessThanOrEqual(must(page.viewportSize()).width);
}

export function personCard(scope: Page | Locator, name: string) {
    return scope.getByRole("region", { name: `Candidate: ${name}`, exact: true });
}

/** A draft card by the person it's to ("Intro email to Priya Natarajan"). */
export function draftCard(scope: Page | Locator, name: string) {
    return scope
        .getByRole("region", { name: new RegExp(`to ${name}$`) })
        .and(scope.locator('[data-card="draft"]'));
}

/** A reply card by the person who replied. */
export function replyCard(scope: Page | Locator, name: string) {
    return scope.getByRole("region", { name: `${name} replied`, exact: true });
}

export function proposalCards(scope: Page | Locator) {
    return scope.getByRole("region", { name: "Suggestion from Parley", exact: true });
}

export function personSheet(page: Page) {
    return page.getByRole("dialog", { name: "Person" });
}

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
    await expect(page.getByRole("button", { name: "Attach a file" })).toBeEnabled({
        timeout: 30_000,
    });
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
