import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  JOB_DESCRIPTION,
  JOB_TITLE,
  PAYMENTS_TITLE,
  apiCall,
  apiGet,
  cardData,
  changeRules,
  deliverReply,
  eventually,
  newAccount,
  onActiveSearch,
  openAs,
  outreachTomas,
  planCard,
  recordedReply,
  send,
  sidebar,
  signedInAt,
  thread,
  todayHeading,
} from "./helpers";

/* Today on the real stack (plan sections 1 and 13, M6): the centered prompt with the morning
   summary and the needs card, which turns into the Today conversation after the recruiter's
   first message; the summary the brief job writes (and its fallback without the model, and one
   written after the conversation has started); the needs and stats cards in the Today
   conversation and in a search's thread, with the needs card's Start review and Open; the
   week's pipeline, checked against GET /api/cards down to the 12-day sparkline, each search's
   trend and status pill, a reply moving today's count, and the empty card of a recruiter with
   nothing sourced; the keyboard; loading and failure of the summary and of the Today
   conversation; and both themes. FakeLLM answers for
   Parley and the worker runs the brief job. */

type ThreadRow = { id: string; search_id: string | null; speaker: string; body: string; cards: { type: string; ref: string }[] };

async function todayThread(request: Parameters<typeof apiGet>[0], account: { token: string }): Promise<ThreadRow[]> {
  return (await apiGet<{ messages: ThreadRow[] }>(request, account, "/api/messages?today=1")).messages;
}

async function needsTotal(request: Parameters<typeof apiGet>[0], account: { token: string }): Promise<number> {
  return (await apiGet<{ total: number }>(request, account, "/api/needs/count")).total;
}

type TodayState = {
  summary: { message_id: string; body: string; cards: { type: string; ref: string }[] } | null;
  needs_key: string;
  stats_key: string;
  date: string;
  brief_at: string;
  brief_due_at: string;
  tz: string;
};

/** The North American zones Ground rules offers (src/lib/rules.ts). */
const ZONES = [
  "America/St_Johns",
  "America/Halifax",
  "America/Toronto",
  "America/Winnipeg",
  "America/Regina",
  "America/Edmonton",
  "America/Vancouver",
  "America/Anchorage",
  "Pacific/Honolulu",
];

/** The hour now in `tz`, 0 to 23. */
function hourIn(tz: string): number {
  return Number(new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", hourCycle: "h23" }).format(new Date()));
}

/** A zone other than the browser's where the hour now passes `ok`. The zones span six and a half
    hours, so one always fits the checks below whatever time the specs run. */
function zoneWhere(ok: (hour: number) => boolean, notThis: string): string {
  const zone = ZONES.find((z) => z !== notThis && ok(hourIn(z)));
  if (!zone) throw new Error("no zone fits the hour");
  return zone;
}

async function browserZone(page: Page): Promise<string> {
  return page.evaluate(() => Intl.DateTimeFormat().resolvedOptions().timeZone);
}

/** "Saturday, November 28" for "2026-11-28", as Today writes the recruiter's day. */
function dayLine(isoDate: string): string {
  const [y, m, d] = isoDate.split("-").map(Number);
  return new Date(y!, m! - 1, d!).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
}

/** The line Today shows with no summary, worked out from GET /api/today the way the page does. */
function noSummaryText(state: TodayState, zone: string): string {
  if (Date.now() < new Date(state.brief_due_at).getTime()) {
    const [h, m] = state.brief_at.split(":").map(Number);
    const time = new Date(2026, 0, 1, h!, m!).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
    const where = zone === state.tz ? "" : ` ${state.tz.split("/").pop()!.replace(/_/g, " ")} time`;
    return `Your summary of the day arrives at ${time}${where}. Until then, here's what's waiting.`;
  }
  return "There's no summary yet today. Here's what's waiting.";
}

function fileWith(name: string, contents: string): string {
  const dir = mkdtempSync(join(tmpdir(), "parley-e2e-"));
  const path = join(dir, name);
  writeFileSync(path, contents);
  return path;
}

async function todayState(request: Parameters<typeof apiGet>[0], account: { token: string }): Promise<TodayState> {
  return apiGet<TodayState>(request, account, "/api/today");
}

type Funnel = { sourced: number; qualified: number; contacted: number; replied: number; interested: number; handed_off: number };
type SearchStatus = "draft" | "live" | "paused" | "closed";
type StatsData = {
  title: string;
  reply_rate: number | null;
  funnel: Funnel;
  trend: number[];
  searches: { search_id: string; title: string; status: SearchStatus; funnel: Funnel; reply_rate: number | null; trend: number[] }[];
};

const STATUS_PILLS: Record<SearchStatus, string | null> = { draft: "Draft", live: null, paused: "Paused", closed: "Closed" };

/** The sparkline's accessible name for a trend from the API ("4 replies in the last 12 days"),
    worked out here rather than with the web's own helper, so a wrong sum on either side shows. */
function trendName(trend: number[]): string {
  const total = trend.slice(-12).reduce((a, b) => a + b, 0);
  return `${total} repl${total === 1 ? "y" : "ies"} in the last 12 days`;
}

function trendTotal(trend: number[]): number {
  return trend.reduce((a, b) => a + b, 0);
}

async function statsOf(request: Parameters<typeof apiGet>[0], account: { token: string }, key: string): Promise<StatsData> {
  return (await cardData(request, account, key)) as unknown as StatsData;
}

const FUNNEL_LABELS: [keyof Funnel, string][] = [
  ["sourced", "Sourced"],
  ["qualified", "Qualified"],
  ["contacted", "Contacted"],
  ["replied", "Replied"],
  ["interested", "Interested"],
  ["handed_off", "Handed off"],
];

/** The funnel's rows as the stats card draws them ("Sourced214"), from the API's numbers. */
function funnelText(funnel: Funnel): string[] {
  return FUNNEL_LABELS.map(([key, label]) => `${label}${funnel[key].toLocaleString("en-US")}`);
}

/** The plain summary's first sentence (morning.plain_summary), which the scripted Planner's
    summary never starts with. */
const PLAIN_SUMMARY = /^(One thing is waiting on you: |\d+ things are waiting on you: |Nothing is waiting on you this morning\.)/;
/** The scripted Planner's first sentence (agents/fake.py, fake_morning). */
const PLANNER_SUMMARY = /^(Yesterday \d+ messages? went out and \d+ repl(y|ies) came in\.|Your searches were quiet yesterday: nothing went out and no replies came in\.)/;

/** The first few words of a message, without Markdown, for finding it on the page. */
function firstWords(body: string): string {
  return body.replace(/[*_#]/g, "").split(/\s+/).slice(0, 4).join(" ");
}

/** Sends one of the Today conversation's chips, as a recruiter clicking it and pressing Enter. */
async function sendChip(page: Page, chip: string): Promise<void> {
  await page.getByRole("button", { name: chip }).click();
  const box = page.getByLabel("Message Parley");
  await expect(box).toHaveValue(chip);
  await expect(page.getByRole("button", { name: "Send", exact: true })).toBeEnabled();
  await box.press("Enter");
}

/** Parley's answer to the recruiter's last message in the Today conversation, once it has
    finished: the chips are hidden while Parley answers and come back after. */
async function lastAnswer(page: Page): Promise<Locator> {
  await expect(page.getByRole("button", { name: "What needs me today?" })).toBeVisible({ timeout: 15_000 });
  const answer = thread(page).getByRole("article").last();
  await expect(answer).toHaveAccessibleName(/^Parley/);
  await expect(answer).not.toHaveAttribute("aria-busy", "true");
  return answer;
}

/** Puts Today in the conversation, where the chips are, with a first message answered. */
async function startTodayConversation(page: Page): Promise<void> {
  await send(page, "What can you help me with?");
  await expect(thread(page).getByRole("article", { name: /, you$/ })).toContainText("What can you help me with?");
  // The chips come back once Parley has answered.
  await expect(page.getByRole("button", { name: "What needs me today?" })).toBeVisible({ timeout: 15_000 });
}

/** The needs card's line counts, as it draws them. */
async function lineCounts(card: Locator): Promise<number[]> {
  return card.locator("[data-need-line]").evaluateAll((els) => els.map((el) => Number(el.querySelector("span")?.textContent ?? "0")));
}

/** The table row for one search in a stats card, checked against the API's numbers. */
async function expectSearchRow(card: Locator, search: StatsData["searches"][number]): Promise<Locator> {
  const row = card.getByRole("row").filter({ hasText: search.title });
  await expect(row).toHaveCount(1);
  const cells = row.getByRole("cell");
  await expect(cells.nth(1)).toHaveText(String(search.funnel.qualified));
  await expect(cells.nth(2)).toHaveText(String(search.funnel.contacted));
  await expect(cells.nth(3)).toHaveText(String(search.funnel.replied));
  await expect(cells.nth(4)).toHaveText(search.reply_rate === null ? "–" : `${search.reply_rate}%`);
  await expect(cells.nth(5).getByRole("img")).toHaveAccessibleName(trendName(search.trend));
  const pill = STATUS_PILLS[search.status];
  if (pill) await expect(cells.nth(0)).toHaveText(`${search.title}${pill}`);
  else await expect(cells.nth(0)).toHaveText(search.title);
  return row;
}

/** The whole stats card checked against the API: the funnel, the 12-day sparkline and, on the
    recruiter's card, every search's row with its trend and status pill. */
async function expectStats(card: Locator, stats: StatsData): Promise<void> {
  expect(stats.trend).toHaveLength(12);
  await expect(card.getByRole("list", { name: "Funnel" }).getByRole("listitem")).toHaveText(funnelText(stats.funnel));
  await expect(card.getByText("Replies per day, last 12 days")).toBeVisible();
  await expect(card.getByRole("img", { name: /in the last 12 days$/ }).first()).toHaveAccessibleName(trendName(stats.trend));
  for (const search of stats.searches) {
    expect(search.trend).toHaveLength(12);
    await expectSearchRow(card, search);
  }
}

test("a new recruiter's Today: the question, the summary line, nothing waiting, and the composer", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await expect(page.locator("main header").getByText("Morning brief")).toBeVisible();
  const summary = page.getByTestId("today-summary");
  await expect(summary).toBeVisible();
  await expect(summary.getByLabel("Loading the summary")).toHaveCount(0);
  // A new recruiter has no search, so there's no summary: the line says when it comes, or that
  // there isn't one yet, from what GET /api/today reports.
  const state = await todayState(request, account);
  expect(state.summary).toBeNull();
  await expect(summary).toHaveText(noSummaryText(state, await browserZone(page)));
  await expect(page.getByTestId("today-date")).toHaveText(dayLine(state.date));

  const needs = page.getByRole("region", { name: "Needs you" });
  await expect(needs.getByText("Nothing waiting", { exact: true })).toBeVisible();
  await expect(needs).not.toHaveAttribute("data-need", "true");
  await expect(needs.getByRole("button", { name: "Start review" })).toHaveCount(0);
  await expect(page.getByText("You approve every message before it sends")).toBeVisible();
  await expect(page.getByRole("button", { name: "Attach a file" })).toBeEnabled();
});

test("sending from Today turns it into the Today conversation, which belongs to no search", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await send(page, "What can you help me with?");

  const log = page.getByRole("log", { name: "Conversation" });
  await expect(log.getByRole("article", { name: /, you$/ })).toContainText("What can you help me with?");
  await expect(log.getByRole("article", { name: /^Parley/ }).last()).not.toBeEmpty({ timeout: 15_000 });
  await expect(todayHeading(page, account.name)).toHaveCount(0);
  await expect(page.locator("main header").getByText("Conversation")).toBeVisible();

  // The message is in the Today thread, with no search, and no search was made for it.
  const rows = await eventually(
    () => todayThread(request, account),
    (messages) => messages.some((m) => m.speaker === "user") && messages.some((m) => m.speaker !== "user"),
  );
  expect(rows.find((m) => m.speaker === "user")).toMatchObject({ search_id: null, body: "What can you help me with?" });
  await expect(sidebar(page).getByRole("navigation", { name: "Searches" })).toHaveText("No searches yet. Start one with New search.");

  // Coming back today opens on the conversation, and a chip fills the composer.
  await page.reload();
  await expect(page.getByRole("log", { name: "Conversation" }).getByText("What can you help me with?")).toBeVisible();
  await page.getByRole("button", { name: "What needs me today?" }).click();
  await expect(page.getByLabel("Message Parley")).toHaveValue("What needs me today?");
  await expect(page.getByLabel("Message Parley")).toBeFocused();
});

test("a job description pasted on Today starts a search with a plan card in the conversation", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await send(page, JOB_DESCRIPTION);
  await expect(planCard(page, JOB_TITLE).first()).toBeVisible({ timeout: 20_000 });
  await expect(sidebar(page).getByRole("navigation", { name: "Searches" }).getByRole("link", { name: JOB_TITLE })).toBeVisible();
  const searches = await apiGet<{ title: string; status: string }[]>(request, account, "/api/searches");
  expect(searches).toEqual([expect.objectContaining({ title: JOB_TITLE, status: "draft" })]);
});

test("the brief job writes the morning summary, and Today opens on it with the needs and pipeline cards", async ({ page, request }) => {
  // No seeded summary, so nothing has recorded today's: the worker's brief job is the only writer.
  const account = await newAccount(request, "active", { brief: false });
  expect((await todayState(request, account)).summary).toBeNull();
  // A summary time that has already passed today: the worker writes the summary on its next tick.
  await changeRules(request, account, (rules) => ({ ...rules, brief_at: "00:00" }));
  const state = await eventually(
    () => todayState(request, account),
    (today) => today.summary !== null,
    30_000,
  );
  const summary = state.summary!;
  // The scripted Planner wrote it (not the fallback from the facts), with both cards.
  expect(summary.body).toMatch(PLANNER_SUMMARY);
  expect(summary.body).not.toMatch(PLAIN_SUMMARY);
  expect(summary.cards.map((c) => `${c.type}:${c.ref}`)).toEqual([state.needs_key, state.stats_key]);
  // It's the one message in the Today thread: written once.
  expect((await todayThread(request, account)).map((m) => m.id)).toEqual([summary.message_id]);

  await openAs(page, account, "/");
  await expect(todayHeading(page, account.name)).toBeVisible();
  const shown = page.getByTestId("today-summary");
  await expect(shown).toContainText(firstWords(summary.body));
  await expect(shown).not.toContainText("There's no summary yet today.");
  const needs = page.getByRole("region", { name: "Needs you" });
  const pipeline = page.getByRole("region", { name: "Pipeline" });
  await expect(needs.getByText(`${await needsTotal(request, account)} items`, { exact: true })).toBeVisible();
  await expect(pipeline).toBeVisible();
  // The pipeline comes under what needs the recruiter.
  const needsBox = (await needs.boundingBox())!;
  const pipelineBox = (await pipeline.boundingBox())!;
  expect(pipelineBox.y).toBeGreaterThanOrEqual(needsBox.y + needsBox.height);
  const stats = await statsOf(request, account, state.stats_key);
  await expect(pipeline.getByRole("list", { name: "Funnel" }).getByRole("listitem")).toHaveText(funnelText(stats.funnel));
});

test("a summary written after the recruiter has started shows in the Today conversation, with its cards", async ({ page, request }) => {
  const account = await signedInAt(page, request, "active");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await startTodayConversation(page);

  const response = await apiCall(request, account, "POST", "/api/dev/brief");
  expect(response.ok(), await response.text()).toBe(true);
  const { message_id } = (await response.json()) as { message_id: string };
  const state = await todayState(request, account);
  expect(state.summary?.message_id).toBe(message_id);
  const words = firstWords(state.summary!.body);

  // No reload: the open page reads the thread again and the summary arrives on its own, as the
  // newest message, after the recruiter's and Parley's answer.
  await expect(thread(page).getByText("What can you help me with?")).toBeVisible();
  await expect(todayHeading(page, account.name)).toHaveCount(0);
  const brief = thread(page).getByRole("article").last();
  await expect(brief).toContainText(words, { timeout: 25_000 });
  await expect(brief).toHaveAccessibleName(/^Parley/);
  await expect(brief.getByRole("region", { name: "Needs you" }).getByText(`${await needsTotal(request, account)} items`, { exact: true })).toBeVisible();
  const stats = await statsOf(request, account, state.stats_key);
  await expect(brief.getByRole("region", { name: "Pipeline" }).getByRole("list", { name: "Funnel" }).getByRole("listitem")).toHaveText(funnelText(stats.funnel));
});

test("before the summary's time, Today says when it arrives on the recruiter's clock, next to what's waiting", async ({ page, request }) => {
  const account = await newAccount(request, "new", { brief: false });
  await openAs(page, account, "/");
  await expect(todayHeading(page, account.name)).toBeVisible();
  // A zone other than the browser's where it isn't yet 23:00, so 23:30 is still to come today.
  const tz = zoneWhere((hour) => hour < 23, await browserZone(page));
  await changeRules(request, account, (rules) => ({ ...rules, brief_at: "23:30", quiet_hours: { ...rules.quiet_hours, tz } }));
  const state = await todayState(request, account);
  expect(state.summary).toBeNull();
  expect(state.tz).toBe(tz);
  expect(new Date(state.brief_due_at).getTime()).toBeGreaterThan(Date.now());

  await page.reload();
  const city = tz.split("/").pop()!.replace(/_/g, " ");
  const summary = page.getByTestId("today-summary");
  // The time is the recruiter's 23:30, not 23:30 moved onto the browser's clock.
  await expect(summary).toHaveText(`Your summary of the day arrives at 11:30 PM ${city} time. Until then, here's what's waiting.`);
  await expect(page.getByTestId("today-date")).toHaveText(dayLine(state.date));
  const needs = page.getByRole("region", { name: "Needs you" });
  await expect(needs.getByText("Nothing waiting", { exact: true })).toBeVisible();
  const summaryBox = (await summary.boundingBox())!;
  expect((await needs.boundingBox())!.y).toBeGreaterThan(summaryBox.y);
});

test("after the summary's time with none written, Today says there's no summary yet", async ({ page, request }) => {
  // A new recruiter has no open search, so the brief job never picks them up (morning.due_query):
  // the summary stays unwritten however long the spec takes.
  const account = await newAccount(request, "new", { brief: false });
  await openAs(page, account, "/");
  const tz = zoneWhere((hour) => hour >= 1, await browserZone(page));
  await changeRules(request, account, (rules) => ({ ...rules, brief_at: "00:00", quiet_hours: { ...rules.quiet_hours, tz } }));
  const state = await todayState(request, account);
  expect(state.summary).toBeNull();
  expect(new Date(state.brief_due_at).getTime()).toBeLessThan(Date.now());

  await page.reload();
  await expect(page.getByTestId("today-summary")).toHaveText("There's no summary yet today. Here's what's waiting.");
  await expect(page.getByRole("region", { name: "Needs you" }).getByText("Nothing waiting", { exact: true })).toBeVisible();
  // Still nothing written after a few of the worker's one-second ticks.
  await page.waitForTimeout(3_000);
  expect((await todayState(request, account)).summary).toBeNull();
  expect(await todayThread(request, account)).toEqual([]);
});

test("a summary written while Today is open fills in on the prompt without a reload", async ({ page, request }) => {
  // A new recruiter has no open search, so the worker never writes their summary on its own,
  // and a summary time still to come.
  const account = await newAccount(request, "new", { brief: false });
  const tz = zoneWhere((hour) => hour < 23, "");
  await changeRules(request, account, (rules) => ({ ...rules, brief_at: "23:30", quiet_hours: { ...rules.quiet_hours, tz } }));
  await openAs(page, account, "/");
  await expect(todayHeading(page, account.name)).toBeVisible();
  const summary = page.getByTestId("today-summary");
  await expect(summary).toContainText("Your summary of the day arrives at 11:30 PM");

  const response = await apiCall(request, account, "POST", "/api/dev/brief");
  expect(response.ok(), await response.text()).toBe(true);
  const state = await todayState(request, account);
  expect(state.summary).not.toBeNull();

  await expect(summary).toContainText(firstWords(state.summary!.body), { timeout: 25_000 });
  await expect(summary).not.toContainText("arrives at");
  await expect(todayHeading(page, account.name)).toBeVisible();
  // The summary's needs card is the one under it.
  expect(state.summary!.cards.map((c) => `${c.type}:${c.ref}`)).toContain(state.needs_key);
  await expect(page.getByRole("region", { name: "Needs you" }).getByText("Nothing waiting", { exact: true })).toBeVisible();
});

test("a job description attached on Today starts a search from the file, in the Today conversation", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await page.getByTestId("attach-input").setInputFiles(fileWith("staff-data-engineer.txt", JOB_DESCRIPTION));
  const attached = page.getByRole("list", { name: "Attached files" });
  await expect(attached.getByText("staff-data-engineer.txt")).toBeVisible();
  await expect(attached.getByText("1 page")).toBeVisible();
  await send(page, "New req from the data team.");

  // Today becomes the conversation, with the file on the recruiter's message and a plan card.
  const mine = thread(page).getByRole("article", { name: /, you$/ });
  await expect(mine).toContainText("New req from the data team.");
  await expect(mine.getByRole("region", { name: "File: staff-data-engineer.txt" })).toBeVisible();
  await expect(planCard(page, JOB_TITLE).first()).toBeVisible({ timeout: 20_000 });
  await expect(page).toHaveURL(/\/$/);
  await expect(sidebar(page).getByRole("navigation", { name: "Searches" }).getByRole("link", { name: JOB_TITLE })).toBeVisible();

  // The message is in the Today thread, with no search, and carries the file.
  const rows = await eventually(
    () => todayThread(request, account),
    (messages) => messages.some((m) => m.speaker === "user"),
  );
  const message = rows.find((m) => m.speaker === "user")!;
  expect(message).toMatchObject({ search_id: null, body: "New req from the data team." });
  expect(message.cards.filter((c) => c.type === "file")).toHaveLength(1);
  const searches = await apiGet<{ title: string; status: string }[]>(request, account, "/api/searches");
  expect(searches).toEqual([expect.objectContaining({ title: JOB_TITLE, status: "draft" })]);
});

test("when the model can't be used, the summary is written from the facts and still has its cards", async ({ page, request }) => {
  const account = await newAccount(request, "active", { brief: false });
  // The Today conversation's allowance is spent, so the summary is written without the model.
  const response = await apiCall(request, account, "POST", "/api/dev/brief", { allowance_spent: true });
  expect(response.ok(), await response.text()).toBe(true);
  const { message_id } = (await response.json()) as { message_id: string };
  const state = await todayState(request, account);
  expect(state.summary?.message_id).toBe(message_id);
  expect(state.summary!.body).toMatch(PLAIN_SUMMARY);
  expect(state.summary!.cards.map((c) => `${c.type}:${c.ref}`)).toEqual([state.needs_key, state.stats_key]);

  await openAs(page, account, "/");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await expect(page.getByTestId("today-summary")).toHaveText(state.summary!.body);
  const needs = page.getByRole("region", { name: "Needs you" });
  await expect(needs.getByText(`${await needsTotal(request, account)} items`, { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Pipeline" })).toBeVisible();
});

test("asking what needs me in the Today conversation shows the needs card, and its Open and Start review go to Needs you", async ({ page, request }) => {
  const account = await signedInAt(page, request, "active");
  await startTodayConversation(page);
  await sendChip(page, "What needs me today?");
  await expect(thread(page).getByRole("article", { name: /, you$/ }).last()).toContainText("What needs me today?");
  const answer = await lastAnswer(page);
  const card = answer.getByRole("region", { name: "Needs you" });
  await expect(card).toBeVisible();

  const total = await needsTotal(request, account);
  expect(total).toBeGreaterThan(1);
  await expect(answer).toContainText(`${total} things are waiting on you.`);
  await expect(card.getByText(`${total} items`, { exact: true })).toBeVisible();
  await expect(card).toHaveAttribute("data-need", "true");
  await expect(card.locator("[data-need-line]").first()).toBeVisible();
  expect((await lineCounts(card)).reduce((a, b) => a + b, 0)).toBe(total);

  const first = card.locator("[data-need-line]").first();
  const key = await first.getAttribute("data-need-line");
  const tab = { people: "People", drafts: "Messages", replies: "Replies", handoffs: "Handed to you", notices: "Checks" }[key ?? ""];
  expect(tab, `line ${key}`).toBeDefined();
  await first.getByRole("button", { name: /^Open / }).click();
  await expect(page).toHaveURL(/\/needs\?tab=/);
  await expect(page.getByRole("tab", { name: new RegExp(`^${tab}`) })).toHaveAttribute("aria-selected", "true");

  await page.goBack();
  const again = thread(page).getByRole("article").last().getByRole("region", { name: "Needs you" });
  await again.getByRole("button", { name: "Start review" }).click();
  await expect(page).toHaveURL(/\/needs$/);
  await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();
});

test("asking how my searches are doing shows the pipeline across searches, and a row opens the search", async ({ page, request }) => {
  const account = await signedInAt(page, request, "active");
  const { stats_key } = await todayState(request, account);
  await startTodayConversation(page);
  await sendChip(page, "How are my searches doing?");
  await expect(thread(page).getByRole("article", { name: /, you$/ }).last()).toContainText("How are my searches doing?");
  const answer = await lastAnswer(page);
  const card = answer.getByRole("region", { name: "Pipeline" });
  await expect(card).toBeVisible();

  const stats = await statsOf(request, account, stats_key);
  await expect(card.getByText("All searches", { exact: true })).toBeVisible();
  await expectStats(card, stats);
  // The recruiter's card adds up the searches' trends.
  expect(trendTotal(stats.trend)).toBe(stats.searches.reduce((sum, s) => sum + trendTotal(s.trend), 0));
  if (stats.reply_rate !== null) await expect(card.getByText(`${stats.reply_rate}% reply rate`, { exact: true })).toBeVisible();
  // A row per open search, with the numbers from the API.
  expect(stats.searches.length).toBeGreaterThan(0);
  await expect(card.getByRole("row")).toHaveCount(stats.searches.length + 1);
  const search = stats.searches[0]!;
  const row = await expectSearchRow(card, search);
  await row.getByRole("link", { name: search.title }).click();
  await expect(page).toHaveURL(new RegExp(`/searches/${search.search_id}$`));
});

test("asking for the reply rate in a search's thread shows that search's pipeline", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  await send(page, "What's the reply rate?");
  await expect(thread(page).getByRole("article", { name: /, you$/ }).last()).toContainText("What's the reply rate?");
  const answer = thread(page).getByRole("article", { name: /^Parley/ }).last();
  const card = answer.getByRole("region", { name: "Pipeline" });
  await expect(card).toBeVisible({ timeout: 15_000 });

  const stats = await statsOf(request, account, `stats:search:${search.id}`);
  expect(stats.title).toBe(PAYMENTS_TITLE);
  // The search's own card: titled with the search, and no table of searches.
  await expect(card.getByText(PAYMENTS_TITLE, { exact: true })).toBeVisible();
  await expect(card.getByText("All searches", { exact: true })).toHaveCount(0);
  await expect(card.getByRole("table")).toHaveCount(0);
  await expect(card.getByRole("list", { name: "Funnel" }).getByRole("listitem")).toHaveText(funnelText(stats.funnel));
  if (stats.reply_rate !== null) {
    await expect(card.getByText(`${stats.reply_rate}% reply rate`, { exact: true })).toBeVisible();
    await expect(answer).toContainText(`a reply rate of ${stats.reply_rate}%`);
  } else {
    await expect(card.getByText(/% reply rate$/)).toHaveCount(0);
  }
});

test("the needs card counts what's waiting, and Start review and Open go to Needs you", async ({ page, request }) => {
  const account = await signedInAt(page, request, "active");
  const total = await needsTotal(request, account);
  expect(total).toBeGreaterThan(1);

  const needs = page.getByRole("region", { name: "Needs you" });
  await expect(needs.getByText(`${total} items`, { exact: true })).toBeVisible();
  await expect(needs).toHaveAttribute("data-need", "true");
  const lines = needs.locator("[data-need-line]");
  await expect(lines.first()).toBeVisible();
  // The lines add up to the total.
  const counts = await lines.evaluateAll((els) => els.map((el) => Number(el.querySelector("span")?.textContent ?? "0")));
  expect(counts.reduce((a, b) => a + b, 0)).toBe(total);

  await needs.getByRole("button", { name: "Start review" }).click();
  await expect(page).toHaveURL(/\/needs$/);
  await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();

  await page.goBack();
  const first = page.getByRole("region", { name: "Needs you" }).locator("[data-need-line]").first();
  const key = await first.getAttribute("data-need-line");
  await first.getByRole("button", { name: /^Open / }).click();
  const tab = { people: "People", drafts: "Messages", replies: "Replies", handoffs: "Handed to you", notices: "Checks" }[key ?? ""];
  if (tab) {
    await expect(page).toHaveURL(/\/needs\?tab=/);
    await expect(page.getByRole("tab", { name: new RegExp(`^${tab}`) })).toHaveAttribute("aria-selected", "true");
  } else {
    await expect(page).toHaveURL(/\/needs/);
  }
});

test("skipping someone from Needs you lowers the count on Today", async ({ page, request }) => {
  // Skipped rather than approved: an approval has the Writer draft an intro a moment later, which
  // puts the count back up, so whether Today shows the lower number would depend on timing.
  const account = await signedInAt(page, request, "active", "/needs");
  const before = await needsTotal(request, account);
  const person = page.locator('[data-review-item^="person:"] [data-card="person"]').first();
  await person.focus();
  await page.keyboard.press("s");
  await expect.poll(() => needsTotal(request, account)).toBe(before - 1);
  await sidebar(page).getByRole("link", { name: "Today", exact: true }).first().click();
  await expect(page.getByRole("region", { name: "Needs you" }).getByText(`${before - 1} item${before - 1 === 1 ? "" : "s"}`, { exact: true })).toBeVisible();
});

test("This week shows the pipeline across every search, and a row opens the search", async ({ page, request }) => {
  const account = await signedInAt(page, request, "active");
  const { stats_key } = await todayState(request, account);
  const stats = await statsOf(request, account, stats_key);
  await page.getByRole("button", { name: "This week" }).click();
  const pop = page.getByRole("dialog", { name: "This week" });
  const pipeline = pop.getByRole("region", { name: "Pipeline" });
  await expect(pipeline).toBeVisible();
  await expectStats(pipeline, stats);
  // The active account's paused search is listed, with its pill; a live one has none.
  const paused = stats.searches.find((s) => s.status === "paused");
  expect(paused, "the active account has a paused search").toBeDefined();
  await expect(pipeline.getByRole("row").filter({ hasText: paused!.title }).getByText("Paused", { exact: true })).toBeVisible();
  const live = stats.searches.find((s) => s.status === "live")!;
  await expect(pipeline.getByRole("row").filter({ hasText: live.title }).getByText(/^(Paused|Closed|Draft)$/)).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(pop).toHaveCount(0);

  // The active account has open searches, so the table has a row for each.
  expect(stats.searches.length).toBeGreaterThan(0);
  const search = stats.searches[0]!;
  await page.getByRole("button", { name: "This week" }).click();
  const row = await expectSearchRow(page.getByRole("dialog", { name: "This week" }).getByRole("region", { name: "Pipeline" }), search);
  await row.getByRole("link").click();
  await expect(page).toHaveURL(new RegExp(`/searches/${search.search_id}$`));
});

test("a reply that comes in adds one to today's replies in the 12-day trend, for the search and in total", async ({ page, request }) => {
  const { account, search, tomas } = await outreachTomas(request);
  const key = (await todayState(request, account)).stats_key;
  const before = await statsOf(request, account, key);
  const row = before.searches.find((s) => s.search_id === search.id)!;
  expect(row).toBeDefined();

  await openAs(page, account, "/");
  await page.getByRole("button", { name: "This week" }).click();
  const pipeline = () => page.getByRole("dialog", { name: "This week" }).getByRole("region", { name: "Pipeline" });
  await expectStats(pipeline(), before);
  await page.keyboard.press("Escape");

  await deliverReply(request, account, tomas, "Happy to chat. Is the role remote?");
  await recordedReply(request, account, tomas);
  const after = await eventually(
    () => statsOf(request, account, key),
    (s) => trendTotal(s.trend) === trendTotal(before.trend) + 1,
  );
  // Today is the trend's last day, in the recruiter's time zone, and only it changed.
  expect(after.trend.slice(0, -1)).toEqual(before.trend.slice(0, -1));
  expect(after.trend.at(-1)).toBe(before.trend.at(-1)! + 1);
  const rowAfter = after.searches.find((s) => s.search_id === search.id)!;
  expect(rowAfter.trend.at(-1)).toBe(row.trend.at(-1)! + 1);
  expect(trendTotal(rowAfter.trend)).toBe(trendTotal(row.trend) + 1);

  await page.reload();
  await page.getByRole("button", { name: "This week" }).click();
  await expect(pipeline().getByRole("img", { name: /in the last 12 days$/ }).first()).toHaveAccessibleName(trendName(after.trend));
  await expectStats(pipeline(), after);
});

test("This week for a new recruiter says there's nothing to count yet, with no funnel or table", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new");
  await expect(todayHeading(page, account.name)).toBeVisible();
  const { stats_key } = await todayState(request, account);
  const stats = await statsOf(request, account, stats_key);
  // The real API's empty payload: nothing counted and no searches.
  expect(Object.values(stats.funnel).every((n) => n === 0)).toBe(true);
  expect(stats.searches).toEqual([]);

  await page.getByRole("button", { name: "This week" }).click();
  const pipeline = page.getByRole("dialog", { name: "This week" }).getByRole("region", { name: "Pipeline" });
  await expect(pipeline).toBeVisible();
  await expect(pipeline.getByText("Nothing to count yet. The numbers start once people are sourced.", { exact: true })).toBeVisible();
  await expect(pipeline.getByRole("list", { name: "Funnel" })).toHaveCount(0);
  await expect(pipeline.getByRole("table")).toHaveCount(0);
  await expect(pipeline.getByRole("img")).toHaveCount(0);
  await expect(pipeline.getByText(/% reply rate$/)).toHaveCount(0);
});

test("the summary's time links to Settings", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  await changeRules(request, account, (rules) => ({ ...rules, brief_at: "06:30" }));
  await openAs(page, account, "/");
  await page.getByRole("link", { name: "Daily at 6:30 AM" }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByLabel("Write my summary of the day at")).toHaveValue("06:30");
});

test("/ puts the cursor in the composer, and N still opens New search", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await page.keyboard.press("/");
  await expect(page.getByLabel("Message Parley")).toBeFocused();
  await expect(page.getByLabel("Message Parley")).toHaveValue("");
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await page.keyboard.press("n");
  await expect(page).toHaveURL(/\/new$/);
});

test("Today shows it's loading, says when it can't be read, and Try again reads it", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  // Holding the request is the only way to see the loading state, and a server error is the one
  // answer the real API won't give on demand.
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  let fail = true;
  await page.route("**/api/today", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    await held;
    if (fail) return route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" });
    return route.continue();
  });
  await openAs(page, account, "/");
  const summary = page.getByTestId("today-summary");
  await expect(summary.getByLabel("Loading the summary")).toBeVisible();
  release();
  await expect(summary.getByRole("alert")).toHaveText("Today's summary couldn't be loaded.");
  // The composer still works while the thread is unavailable.
  await expect(page.getByLabel("Message Parley")).toBeEditable();
  fail = false;
  await summary.getByRole("button", { name: "Try again" }).click();
  await expect(summary.getByRole("alert")).toHaveCount(0);
  await expect(summary.getByLabel("Loading the summary")).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Needs you" })).toBeVisible();
});

test("the Today conversation says when it can't be read, and Try again reads it from the API", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await startTodayConversation(page);
  const rows = await eventually(
    () => todayThread(request, account),
    (messages) => messages.some((m) => m.speaker === "user") && messages.some((m) => m.speaker !== "user"),
  );
  const answer = rows.find((m) => m.speaker !== "user")!;

  // A server error is the one answer the real API won't give on demand, so the thread's read
  // fails here until the recruiter tries again; everything else is the real stack.
  let fail = true;
  let failed = 0;
  await page.route(
    (url) => url.pathname === "/api/messages" && url.searchParams.get("today") === "1",
    async (route) => {
      if (route.request().method() !== "GET" || !fail) return route.continue();
      failed += 1;
      return route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" });
    },
  );
  await page.reload();
  const alert = page.getByRole("alert").filter({ hasText: "Today's conversation couldn't be loaded." });
  await expect(alert).toHaveText("Today's conversation couldn't be loaded.");
  expect(failed).toBeGreaterThan(0);
  // Today knows the conversation has started (GET /api/today), so it stays the conversation.
  await expect(page.locator("main header").getByText("Conversation")).toBeVisible();
  await expect(todayHeading(page, account.name)).toHaveCount(0);
  await expect(thread(page).getByText("What can you help me with?")).toHaveCount(0);
  await expect(page.getByLabel("Message Parley")).toBeEditable();

  fail = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(alert).toHaveCount(0);
  await expect(thread(page).getByRole("article", { name: /, you$/ })).toContainText("What can you help me with?");
  await expect(thread(page).getByRole("article", { name: /^Parley/ }).last()).toContainText(firstWords(answer.body));
});

test("a message the API refuses stays in the box with the reason", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new");
  await expect(todayHeading(page, account.name)).toBeVisible();
  // The API refuses a message naming a file that isn't the recruiter's.
  await page.route("**/api/messages", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    const body = route.request().postDataJSON() as Record<string, unknown>;
    await route.continue({ postData: JSON.stringify({ ...body, files: ["not-a-real-file"] }) });
  });
  await send(page, "Hello there");
  await expect(page.getByRole("alert").filter({ hasText: "file" })).toBeVisible();
  await expect(page.getByLabel("Message Parley")).toHaveValue("Hello there");
  await expect(todayHeading(page, account.name)).toBeVisible();
});

for (const scheme of ["light", "dark"] as const) {
  test(`Today follows a ${scheme} system theme, amber only on the needs card`, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await signedInAt(page, request, "active");
    const needs = page.getByRole("region", { name: "Needs you" });
    await expect(needs).toHaveAttribute("data-need", "true");
    const border = await needs.evaluate((el) => getComputedStyle(el).borderTopColor);
    expect(border).toBe(scheme === "dark" ? "rgb(90, 75, 34)" : "rgb(239, 223, 174)");
    const background = await page.locator("main").evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(background).toBe(scheme === "dark" ? "rgb(19, 20, 22)" : "rgb(255, 255, 255)");
  });
}
