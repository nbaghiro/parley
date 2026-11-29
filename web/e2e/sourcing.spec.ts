import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";

import {
  API_URL,
  JOB_DESCRIPTION,
  JOB_TITLE,
  apiGet,
  cardData,
  createSearch,
  expectSidebarCounts,
  newAccount,
  openAs,
  peopleCard,
  planCard,
  send,
  stageOf,
  thread,
  type SeededAccount,
  type SearchSummary,
} from "./helpers";

/* Sourcing on the real stack (plan 8, M3). Starting a search sets next_source_at, the worker
   (one-second tick in e2e) runs the Sourcer, and its message lands in the open thread without a
   reload: the live search's thread reads the latest page every 3 seconds. FakePeople answers in
   place of People Data Labs and Apollo, and its key steers it: an ordinary key finds people, one
   with "revoked" is accepted when saved and refused when a search runs, one with "unreachable" is
   accepted and then can't be reached, and one with "short" finds only four people, so the search
   runs on to the next provider.

   Covered here, for each provider: the scored shortlist the worker posts (and acting on it, with
   the sidebar's counts following), the notice for each way a search can't run (no people search,
   a refused key, a provider that's down), both providers searched in order with nobody added
   twice, and the chat paths into sourcing: "find more people" with and without a key, and the
   live search's chip "Show me the proposed people". */

const SOURCER_WAIT = { timeout: 15_000 };
const FIT = /^Fit \d+ of 100$/;

/** A payments description: FakePeople's pool is mostly payments and backend people, so the
    shortlist it scores has people above the bar (the data-engineering one in helpers doesn't). */
const PAYMENTS_DESCRIPTION = [
  "Senior Backend Engineer, Payments",
  "Northwind is hiring a Senior Backend Engineer to own its ledger and payouts services. The role is based in",
  "Toronto or remote in Canada and pays $170k to $195k CAD. You need 6+ years of experience with Go and Postgres,",
  "and experience building payments systems in production.",
].join("\n");
const PAYMENTS_TITLE = "Senior Backend Engineer, Payments";

type Row = { candidate_id: string; name: string; fit: number | null; reason: string };

async function startFrom(page: Page, description: string, title: string) {
  await send(page, description);
  const card = planCard(page, title);
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Start search" }).click();
  await expect(card.getByText("Live", { exact: true })).toBeVisible();
}

type Provider = "pdl" | "apollo";
type Keys = Partial<Record<Provider, string>>;

async function connect(request: APIRequestContext, account: SeededAccount, provider: Provider, key: string) {
  const saved = await request.put(`${API_URL}/api/connections/${provider}`, {
    headers: { Authorization: `Bearer ${account.token}` },
    data: { key },
  });
  expect(saved.ok(), await saved.text()).toBe(true);
}

async function connectPdl(request: APIRequestContext, account: SeededAccount, key: string) {
  await connect(request, account, "pdl", key);
}

/** A new recruiter on a new draft search's thread, with people search keys if given (a bare
    string is a People Data Labs key). */
async function onNewSearch(page: Page, request: APIRequestContext, keys?: string | Keys) {
  const account = await newAccount(request, "new");
  const given: Keys = typeof keys === "string" ? { pdl: keys } : (keys ?? {});
  for (const provider of ["pdl", "apollo"] as const) {
    const key = given[provider];
    if (key) await connect(request, account, provider, key);
  }
  const search = await createSearch(request, account);
  await openAs(page, account, `/searches/${search.id}`);
  return { account, search };
}

/** The `started` account's live Payments search, with nobody in it yet. */
async function onStartedSearch(page: Page, request: APIRequestContext, key?: string) {
  const account = await newAccount(request, "started");
  if (key) await connectPdl(request, account, key);
  const [search] = await apiGet<SearchSummary[]>(request, account, "/api/searches");
  if (!search) throw new Error("the started account has no search");
  await openAs(page, account, `/searches/${search.id}`);
  await expect(page.getByLabel("Message Parley")).toBeVisible();
  return { account, search };
}

function notice(page: Page, text: string): Locator {
  return thread(page).locator('[data-card="notice"]').filter({ hasText: text });
}

function lastReply(page: Page) {
  return thread(page).locator('article[aria-label^="Parley"]').last();
}

/** Checks the worker's shortlist card against the API: its title, a row per proposed person (up
    to the card's limit of 20), and a fit and a reason on every row. Returns the API's rows. */
async function expectShortlist(page: Page, request: APIRequestContext, account: SeededAccount, searchId: string): Promise<Row[]> {
  const data = await cardData(request, account, `people:search:${searchId}:proposed`);
  const total = data.total as number;
  const rows = data.rows as Row[];
  expect(total).toBeGreaterThan(0);
  const card = peopleCard(page, `${total} proposed ${total === 1 ? "person" : "people"}`).last();
  await expect(card).toBeVisible();
  const shown = card.locator("li[data-row]");
  await expect(shown).toHaveCount(Math.min(total, 20));
  for (const r of rows) {
    const line = shown.filter({ has: page.getByRole("button", { name: r.name, exact: true }) });
    await expect(line.getByLabel(FIT)).toHaveAccessibleName(`Fit ${r.fit} of 100`);
    expect(r.reason).not.toBe("");
    await expect(line).toContainText(r.reason);
  }
  return rows;
}

test("with no people search connected, the Sourcer's notice arrives and Open Settings goes to Settings", async ({ page, request }) => {
  await onNewSearch(page, request);
  await startFrom(page, JOB_DESCRIPTION, JOB_TITLE);

  const waiting = notice(page, "no people search is connected");
  await expect(waiting).toBeVisible(SOURCER_WAIT);
  await waiting.getByRole("button", { name: "Open Settings" }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByRole("heading", { name: "People search" })).toBeVisible();

  // The notice is resolved, so going back shows it done.
  await page.goBack();
  await expect(notice(page, "no people search is connected").getByText("Resolved")).toBeVisible();
});

test("with a key connected, starting a search brings a scored shortlist into the thread, and it can be approved from there", async ({ page, request }) => {
  const { account, search } = await onNewSearch(page, request, "e2e-pdl-key-7f2a");
  await startFrom(page, PAYMENTS_DESCRIPTION, PAYMENTS_TITLE);

  await expect(thread(page).getByText(/^I scored \d+ people, and \d+ clears? your bar\./)).toBeVisible(SOURCER_WAIT);
  const rows = await expectShortlist(page, request, account, search.id);
  // Nobody the Sourcer added is left unscored.
  const everyone = await cardData(request, account, `people:search:${search.id}:all`);
  expect((everyone.rows as Row[]).every((r) => r.fit !== null)).toBe(true);
  // The poll that brought the card also read the sidebar again: the search's count and Needs you
  // rose to the proposed total (this recruiter has one search, and nothing else waits).
  const proposed = (await cardData(request, account, `people:search:${search.id}:proposed`)).total as number;
  await expectSidebarCounts(page, search.id, { search: proposed, total: proposed });

  // The worker's card is a working card: approve the top person from it.
  const top = rows[0]!;
  const card = peopleCard(page).last();
  await card.getByRole("checkbox", { name: `Select ${top.name}` }).check();
  await card.getByRole("button", { name: "Approve selected" }).click();
  await expect(card.getByRole("status")).toHaveText("Approved 1 person.");
  expect(await stageOf(request, account, top.candidate_id)).toBe("approved");
  await expectSidebarCounts(page, search.id, { search: proposed - 1, total: proposed - 1 });
});

test("with only an Apollo key, the shortlist comes from Apollo", async ({ page, request }) => {
  const { account, search } = await onNewSearch(page, request, { apollo: "e2e-apollo-key-3c4d" });
  await startFrom(page, PAYMENTS_DESCRIPTION, PAYMENTS_TITLE);

  await expect(thread(page).getByText(/^I scored \d+ people, and \d+ clears? your bar\./)).toBeVisible(SOURCER_WAIT);
  const rows = await expectShortlist(page, request, account, search.id);
  const everyone = (await cardData(request, account, `people:search:${search.id}:all`)).rows as Row[];
  for (const r of everyone) {
    const person = await cardData(request, account, `person:candidate:${r.candidate_id}`);
    expect((person.origin as { kind: string }).kind).toBe("apollo");
  }
  const proposed = (await cardData(request, account, `people:search:${search.id}:proposed`)).total as number;
  await expectSidebarCounts(page, search.id, { search: proposed, total: proposed });

  // The sheet names where the person came from.
  await peopleCard(page).last().getByRole("button", { name: rows[0]!.name, exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Candidate" })).toContainText("Apollo");
});

test("with both keys, People Data Labs is searched first, then Apollo, and nobody appears twice", async ({ page, request }) => {
  const { account, search } = await onNewSearch(page, request, { pdl: "e2e-pdl-short-key-1a2b", apollo: "e2e-apollo-key-3c4d" });
  await startFrom(page, PAYMENTS_DESCRIPTION, PAYMENTS_TITLE);

  await expect(thread(page).getByText(/^I scored 10 people, and \d+ clears? your bar\./)).toBeVisible(SOURCER_WAIT);
  await expectShortlist(page, request, account, search.id);
  const everyone = (await cardData(request, account, `people:search:${search.id}:all`)).rows as Row[];
  expect(everyone).toHaveLength(10);
  expect(new Set(everyone.map((r) => r.name)).size).toBe(10);
  const kinds: string[] = [];
  const profiles = new Set<string>();
  for (const r of everyone) {
    const person = await cardData(request, account, `person:candidate:${r.candidate_id}`);
    kinds.push((person.origin as { kind: string }).kind);
    profiles.add(String((person.reach as { linkedin?: string }).linkedin));
  }
  // People Data Labs found four, then Apollo's first four were the same people and were skipped.
  expect(kinds.filter((k) => k === "pdl")).toHaveLength(4);
  expect(kinds.filter((k) => k === "apollo")).toHaveLength(6);
  expect(profiles.size).toBe(10);

  // On screen, each person is on the card once.
  const names = await peopleCard(page)
    .last()
    .locator("li[data-row]")
    .evaluateAll((items) => items.map((li) => li.getAttribute("aria-label")!.split(",")[0]));
  expect(new Set(names).size).toBe(names.length);
});

test("an Apollo key refused when searching says so, and Settings shows it stopped working", async ({ page, request }) => {
  await onNewSearch(page, request, { apollo: "e2e-revoked-key-8e3f" });
  await startFrom(page, PAYMENTS_DESCRIPTION, PAYMENTS_TITLE);

  const refused = notice(page, "Apollo refused your key, so Parley stopped searching there.");
  await expect(refused).toBeVisible(SOURCER_WAIT);
  await expect(peopleCard(page)).toHaveCount(0);
  await refused.getByRole("button", { name: "Open Settings" }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByTestId("apollo-status")).toHaveText("The key stopped working. Paste a new one.");
  await expect(page.getByTestId("pdl-status")).toHaveText("Not connected");
  await expect(page.getByRole("region", { name: "Apollo" }).getByLabel("Apollo API key")).toBeVisible();
});

test("Apollo out of reach gets a notice without a fix, and its key stays connected", async ({ page, request }) => {
  await onNewSearch(page, request, { apollo: "e2e-unreachable-key-8e3f" });
  await startFrom(page, PAYMENTS_DESCRIPTION, PAYMENTS_TITLE);

  const down = notice(page, "Apollo couldn't be reached, so Parley found nobody new there this time.");
  await expect(down).toBeVisible(SOURCER_WAIT);
  await expect(down).toContainText("Your key is fine.");
  await expect(down.getByRole("button", { name: "Open Settings" })).toHaveCount(0);
  await expect(peopleCard(page)).toHaveCount(0);

  await page.goto("/settings");
  await expect(page.getByTestId("apollo-status")).toHaveText("Connected, Key ending 8e3f");
});

test("with the data-engineering description, the shortlist card says nobody clears the bar yet", async ({ page, request }) => {
  const { account, search } = await onNewSearch(page, request, "e2e-pdl-key-7f2a");
  await startFrom(page, JOB_DESCRIPTION, JOB_TITLE);
  await expect(thread(page).getByText(/^I scored \d+ people\. Nobody new clears your bar yet\./)).toBeVisible(SOURCER_WAIT);
  const card = peopleCard(page, "0 proposed people");
  await expect(card).toContainText("No one is waiting for your approval.");
  const everyone = await cardData(request, account, `people:search:${search.id}:all`);
  expect(everyone.total).toBeGreaterThan(0);
});

test("a key the provider refuses when searching stops the search there, says so, and shows in Settings", async ({ page, request }) => {
  await onNewSearch(page, request, "e2e-revoked-key-5c1d");
  await startFrom(page, PAYMENTS_DESCRIPTION, PAYMENTS_TITLE);

  const refused = notice(page, "People Data Labs refused your key, so Parley stopped searching there.");
  await expect(refused).toBeVisible(SOURCER_WAIT);
  await expect(peopleCard(page)).toHaveCount(0);
  await refused.getByRole("button", { name: "Open Settings" }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByTestId("pdl-status")).toHaveText("The key stopped working. Paste a new one.");
  await expect(page.getByRole("region", { name: "People Data Labs" }).getByLabel("People Data Labs API key")).toBeVisible();
});

test("a provider that can't be reached gets a notice without a fix, and the key stays connected", async ({ page, request }) => {
  await onNewSearch(page, request, "e2e-unreachable-key-5c1d");
  await startFrom(page, PAYMENTS_DESCRIPTION, PAYMENTS_TITLE);

  const down = notice(page, "People Data Labs couldn't be reached, so Parley found nobody new there this time.");
  await expect(down).toBeVisible(SOURCER_WAIT);
  await expect(down).toContainText("Your key is fine.");
  await expect(down.getByRole("button", { name: "Open Settings" })).toHaveCount(0);
  await down.getByRole("button", { name: "Dismiss" }).click();
  await expect(down.getByText("Resolved")).toBeVisible();

  await page.goto("/settings");
  await expect(page.getByTestId("pdl-status")).toHaveText("Connected, Key ending 5c1d");
});

test("the live chip shows the proposed people on a card", async ({ page, request }) => {
  await onStartedSearch(page, request);
  await page.getByRole("button", { name: "Show me the proposed people" }).click();
  await expect(page.getByLabel("Message Parley")).toHaveValue("Show me the proposed people");
  await page.getByLabel("Message Parley").press("Enter");

  const card = peopleCard(page, "0 proposed people");
  await expect(card).toBeVisible(SOURCER_WAIT);
  await expect(card).toContainText("No one is waiting for your approval.");
  await expect(lastReply(page)).toContainText("Nobody is waiting on you in this search right now.");
});

test("asking for more people without a key says it can only score, and the Sourcer's notice follows", async ({ page, request }) => {
  await onStartedSearch(page, request);
  await send(page, "Can you find more people?");
  // The Planner's answer, found by its text: the worker's Sourcer can post after it, so it isn't
  // always the last message.
  await expect(thread(page).getByRole("article", { name: "Parley, Planner" }).filter({ hasText: "I've asked the Sourcer to run, but no people search is connected, so it can only score people already added." })).toBeVisible(SOURCER_WAIT);
  await expect(notice(page, "no people search is connected")).toBeVisible(SOURCER_WAIT);
});

test("asking for more people with a key brings a scored shortlist in through the poll", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request, "e2e-pdl-key-7f2a");
  await send(page, "Find more people for this search");
  // The Planner's answer, found by its text: the worker's Sourcer can post after it, so it isn't
  // always the last message.
  await expect(thread(page).getByRole("article", { name: "Parley, Planner" }).filter({ hasText: "I've asked the Sourcer to look now. New people will appear here in a minute or two." })).toBeVisible(SOURCER_WAIT);

  await expect(thread(page).getByText(/^I scored \d+ people, and \d+ clears? your bar\./)).toBeVisible(SOURCER_WAIT);
  await expectShortlist(page, request, account, search.id);
});
