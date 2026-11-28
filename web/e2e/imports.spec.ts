import { fileURLToPath } from "node:url";

import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";

import { API_URL, apiGet, candidateSheet, cardData, newAccount, openAs, peopleCard, send, stageOf, thread, type SearchSummary } from "./helpers";

/* Adding people to a live search (plan 2, M3) on the real stack, from the search's composer: a
   pasted LinkedIn profile, LinkedIn profile URLs (with and without a people search to fill them
   in), a LinkedIn "Save to PDF" profile, and CSV exports from LinkedIn Recruiter, Sales Navigator
   and the connections export. The Planner hands each to import_candidates (FakeLLM scripts that
   turn), which scores the people and shows them on a people card of everyone waiting ("N new
   people"). Then the ways an import comes to nothing: a CSV with no columns Parley knows, text
   that isn't a profile, the same person twice, and a closed search.

   The `started` demo account has a live Payments search with nobody in it yet, so every person on
   the card came from the import under test. */

const fixture = (name: string) => fileURLToPath(new URL(`./fixtures/${name}`, import.meta.url));

const PROFILE = [
  "Rosa Delgado",
  "She/Her",
  "Staff Data Engineer at Lakeview | Airflow, Spark, Python",
  "Vancouver, British Columbia, Canada Contact info",
  "About",
  "Data engineer who runs the pricing pipelines at Lakeview.",
  "Experience",
  "Staff Data Engineer",
  "Lakeview · Full-time",
  "Jan 2020 - Present · 5 yrs",
  "Vancouver, British Columbia, Canada",
  "Skills",
  "Airflow",
  "Spark",
  "Python",
].join("\n");

const FIT = /^Fit \d+ of 100$/;
const REPLY_WAIT = { timeout: 15_000 };

type Row = { candidate_id: string; name: string; fit: number | null; stage: string; title: string };

async function onStartedSearch(page: Page, request: APIRequestContext) {
  const account = await newAccount(request, "started");
  const [search] = await apiGet<SearchSummary[]>(request, account, "/api/searches");
  if (!search) throw new Error("the started account has no search");
  await openAs(page, account, `/searches/${search.id}`);
  await expect(page.getByLabel("Message Parley")).toBeVisible();
  return { account, search };
}

/** Everyone waiting in the search, read through the real API. */
async function waiting(request: APIRequestContext, account: { token: string }, searchId: string): Promise<Row[]> {
  const card = await cardData(request, account, `people:search:${searchId}:new:100`);
  return card.rows as Row[];
}

/** A row on a people card, by the person's name. */
function row(card: Locator, name: string) {
  return card.locator("li[data-row]").filter({ has: card.page().getByRole("button", { name, exact: true }) });
}

/** Parley's newest message in the thread. */
function lastReply(page: Page) {
  return thread(page).locator('article[aria-label^="Parley"]').last();
}

async function attachAndSend(page: Page, file: string, text: string) {
  await page.getByTestId("attach-input").setInputFiles(fixture(file));
  await expect(page.getByRole("list", { name: "Attached files" })).toContainText(file);
  await send(page, text);
}

/** Opens the person from the card and returns the sheet's "How to reach them" section. */
async function reachOf(page: Page, card: Locator, name: string) {
  await card.getByRole("button", { name, exact: true }).click();
  const sheet = candidateSheet(page);
  await expect(sheet.getByRole("heading", { name, level: 2 })).toBeVisible();
  return sheet.getByRole("region", { name: "How to reach them" });
}

test("a pasted LinkedIn profile is scored onto the people card, and pasting it again adds no one", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request);
  await expect(page.getByLabel("Message Parley")).toHaveAttribute("placeholder", "Ask Parley, or paste a LinkedIn profile to add someone");
  await send(page, PROFILE);

  const card = peopleCard(page, "1 new person");
  await expect(card).toBeVisible(REPLY_WAIT);
  await expect(lastReply(page)).toContainText("I added 1 person.");
  const rosa = row(card, "Rosa Delgado");
  await expect(rosa).toContainText("Staff Data Engineer at Lakeview");
  await expect(rosa.getByLabel(FIT)).toBeVisible();

  const [person] = await waiting(request, account, search.id);
  expect(person).toMatchObject({ name: "Rosa Delgado", stage: "new" });
  expect(person!.fit).not.toBeNull();
  expect(await stageOf(request, account, person!.candidate_id)).toBe("new");

  const reach = await reachOf(page, card, "Rosa Delgado");
  await expect(reach).toContainText("Pasted profile");
  await page.keyboard.press("Escape");
  await expect(candidateSheet(page)).toHaveCount(0);

  // The same profile again is recognised, and the search still holds one Rosa.
  await send(page, PROFILE);
  await expect(lastReply(page)).toContainText("Everyone there is already in this search, so I didn't add anyone.", REPLY_WAIT);
  expect(await waiting(request, account, search.id)).toHaveLength(1);
});

test("an attached LinkedIn profile PDF is read, scored and labelled as a PDF", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request);
  await attachAndSend(page, "linkedin-profile.pdf", "Add this person.");

  const card = peopleCard(page, "1 new person");
  await expect(card).toBeVisible(REPLY_WAIT);
  const kwabena = row(card, "Kwabena Asante");
  await expect(kwabena).toContainText("Staff Engineer, Payments at Harbourline");
  await expect(kwabena.getByLabel(FIT)).toBeVisible();
  const [person] = await waiting(request, account, search.id);
  expect(person).toMatchObject({ name: "Kwabena Asante", stage: "new", title: "Staff Engineer, Payments" });

  const reach = await reachOf(page, card, "Kwabena Asante");
  await expect(reach).toContainText("LinkedIn profile PDF");
  await expect(reach).toContainText("kwabena.asante@harbourline.example");
  await expect(reach).toContainText("Found, not verified yet");
  await expect(reach.getByRole("link", { name: "Open profile" })).toHaveAttribute("href", "https://www.linkedin.com/in/kwabena-asante-e2e");
  await expect(candidateSheet(page).getByRole("region", { name: "Career" })).toContainText("Backend Engineer, Coastal Credit Union");
});

const CSV_IMPORTS = [
  { file: "recruiter-export.csv", note: "Add these people from my Recruiter project.", names: ["Ines Moreau", "Theo Lindqvist"] },
  { file: "sales-navigator.csv", note: "Here's my Sales Navigator lead list.", names: ["Amira Haddad", "Lukas Brandt", "Yara Silva"] },
] as const;

for (const { file, note, names } of CSV_IMPORTS) {
  test(`a CSV export (${file}) puts every person in it on the card, scored`, async ({ page, request }) => {
    const { account, search } = await onStartedSearch(page, request);
    await attachAndSend(page, file, note);

    const card = peopleCard(page, `${names.length} new people`);
    await expect(card).toBeVisible(REPLY_WAIT);
    await expect(card.locator("li[data-row]")).toHaveCount(names.length);
    for (const name of names) await expect(row(card, name).getByLabel(FIT)).toBeVisible();
    const rows = await waiting(request, account, search.id);
    expect(rows.map((r) => r.name).sort()).toEqual([...names].sort());
    expect(rows.every((r) => r.stage === "new" && r.fit !== null)).toBe(true);

    await expect(await reachOf(page, card, names[0])).toContainText("LinkedIn CSV export");
  });
}

test("a connections export is imported without the personal address, and Parley says so", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request);
  await attachAndSend(page, "connections.csv", "Two people from my connections.");

  const card = peopleCard(page, "2 new people");
  await expect(card).toBeVisible(REPLY_WAIT);
  await expect(lastReply(page)).toContainText("1 personal email address was left out. Parley contacts people at work addresses only.");
  const rows = await waiting(request, account, search.id);
  expect(rows.map((r) => r.name).sort()).toEqual(["Ethan Moreno", "Grace Okonkwo"]);

  await expect(await reachOf(page, card, "Ethan Moreno")).toContainText("Not found yet.");
});

test("pasted profile URLs without a people search come in by name, to be filled in later", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request);
  // The name is read from the address, without LinkedIn's random suffix.
  await send(page, "https://www.linkedin.com/in/amara-osei-4a7b2c91\nhttps://www.linkedin.com/in/jordan-blake-e2e");

  const card = peopleCard(page, "2 new people");
  await expect(card).toBeVisible(REPLY_WAIT);
  await expect(row(card, "Amara Osei")).toBeVisible();
  await expect(row(card, "Jordan Blake")).toBeVisible();
  // Nothing to go on but the address, so no title yet.
  const rows = await waiting(request, account, search.id);
  expect(rows.map((r) => r.title)).toEqual(["", ""]);

  const reach = await reachOf(page, card, "Jordan Blake");
  await expect(reach).toContainText("Pasted profile");
  await expect(reach.getByRole("link", { name: "Open profile" })).toHaveAttribute("href", "https://www.linkedin.com/in/jordan-blake-e2e");
});

test("pasted profile URLs are filled in from People Data Labs when a key is connected", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request);
  const connected = await request.put(`${API_URL}/api/connections/pdl`, {
    headers: { Authorization: `Bearer ${account.token}` },
    data: { key: "e2e-pdl-key-7f2a" },
  });
  expect(connected.ok(), await connected.text()).toBe(true);
  await send(page, "https://www.linkedin.com/in/amara-osei-fake\nhttps://www.linkedin.com/in/jordan-blake-e2e");

  const card = peopleCard(page, "2 new people");
  await expect(card).toBeVisible(REPLY_WAIT);
  const amara = row(card, "Amara Osei");
  await expect(amara).toContainText("Staff Engineer, Payments at Lumen Pay");
  await expect(amara.getByLabel(FIT)).toBeVisible();
  await expect(row(card, "Jordan Blake")).toContainText("Senior Software Engineer at Example Systems");
  const rows = await waiting(request, account, search.id);
  expect(rows.find((r) => r.name === "Amara Osei")?.title).toBe("Staff Engineer, Payments");

  const reach = await reachOf(page, card, "Amara Osei");
  await expect(reach).toContainText("amara@lumenpay.example");
  await expect(reach).toContainText("Pasted profile");
});

test("pasted profile URLs are filled in from Apollo when it's the only key connected", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request);
  const connected = await request.put(`${API_URL}/api/connections/apollo`, {
    headers: { Authorization: `Bearer ${account.token}` },
    data: { key: "e2e-apollo-key-3c4d" },
  });
  expect(connected.ok(), await connected.text()).toBe(true);
  await send(page, "https://www.linkedin.com/in/amara-osei-fake\nhttps://www.linkedin.com/in/jordan-blake-e2e");

  const card = peopleCard(page, "2 new people");
  await expect(card).toBeVisible(REPLY_WAIT);
  const amara = row(card, "Amara Osei");
  await expect(amara).toContainText("Staff Engineer, Payments at Lumen Pay");
  await expect(amara.getByLabel(FIT)).toBeVisible();
  await expect(row(card, "Jordan Blake")).toContainText("Senior Software Engineer at Example Systems");
  const rows = await waiting(request, account, search.id);
  expect(rows.find((r) => r.name === "Amara Osei")?.title).toBe("Staff Engineer, Payments");

  // Both were filled in by Apollo, and they stay pasted profiles: enrichment doesn't change where
  // a person came from.
  for (const r of rows) {
    const log = await apiGet<{ entries: { verb: string; data: Record<string, unknown> }[] }>(
      request,
      account,
      `/api/log?subject=${encodeURIComponent(`candidate:${r.candidate_id}`)}`,
    );
    const enriched = log.entries.filter((e) => e.verb === "candidate.enriched");
    expect(enriched.map((e) => e.data.provider)).toEqual(["apollo"]);
  }
  const reach = await reachOf(page, card, "Amara Osei");
  await expect(reach).toContainText("amara@lumenpay.example");
  await expect(reach).toContainText("Pasted profile");
});

test("while an import runs, the reply says who Parley is scoring", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request);
  // FakeLLM waits before each turn of a slow reply, so the import's last status stays up while
  // the Planner works out what to say about it.
  await send(page, PROFILE.replace("at Lakeview.", "at Lakeview. simulate a slow reply"));
  const busy = thread(page).locator('article[aria-busy="true"]');
  await expect(busy.getByRole("status")).toHaveText("Scoring 1 person", { timeout: 10_000 });
  await expect(peopleCard(page, "1 new person")).toBeVisible(REPLY_WAIT);
  await expect(busy).toHaveCount(0, REPLY_WAIT);
  expect((await waiting(request, account, search.id)).map((r) => r.name)).toEqual(["Rosa Delgado"]);
});

test("while a pasted URL is filled in, the reply says whose profile Parley is reading", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request);
  // A "slow" key makes the fake People Data Labs take a couple of seconds over each lookup.
  const connected = await request.put(`${API_URL}/api/connections/pdl`, {
    headers: { Authorization: `Bearer ${account.token}` },
    data: { key: "e2e-pdl-slow-key-9d0e" },
  });
  expect(connected.ok(), await connected.text()).toBe(true);
  // The name comes from the address until the profile is filled in.
  await send(page, "https://www.linkedin.com/in/jordan-blake-4c2d9e10");
  const busy = thread(page).locator('article[aria-busy="true"]');
  await expect(busy.getByRole("status")).toHaveText("Filling in Jordan Blake's profile", { timeout: 10_000 });
  const card = peopleCard(page, "1 new person");
  await expect(card).toBeVisible(REPLY_WAIT);
  await expect(row(card, "Jordan Blake")).toContainText("Senior Software Engineer at Example Systems");
  await expect(busy).toHaveCount(0, REPLY_WAIT);
  expect((await waiting(request, account, search.id)).map((r) => r.title)).toEqual(["Senior Software Engineer"]);
});

test("a profile pasted without a URL, then pasted as a URL, stays one person with the URL filled in", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request);
  await send(
    page,
    [
      "Amara Osei",
      "Staff Engineer, Payments at Lumen Pay",
      "Toronto, Ontario, Canada",
      "About",
      "Leads the ledger and payouts team.",
      "Experience",
      "Staff Engineer, Payments",
      "Lumen Pay · Full-time",
      "Jan 2019 - Present · 6 yrs",
    ].join("\n"),
  );
  await expect(peopleCard(page, "1 new person")).toBeVisible(REPLY_WAIT);
  const [pasted] = await waiting(request, account, search.id);
  expect(pasted!.name).toBe("Amara Osei");

  const connected = await request.put(`${API_URL}/api/connections/pdl`, {
    headers: { Authorization: `Bearer ${account.token}` },
    data: { key: "e2e-pdl-key-7f2a" },
  });
  expect(connected.ok(), await connected.text()).toBe(true);
  await send(page, "https://www.linkedin.com/in/amara-osei-fake");
  await expect(lastReply(page)).toContainText("Everyone there is already in this search, so I didn't add anyone.", REPLY_WAIT);

  const rows = await waiting(request, account, search.id);
  expect(rows.map((r) => r.candidate_id)).toEqual([pasted!.candidate_id]);
  const person = await cardData(request, account, `person:candidate:${pasted!.candidate_id}`);
  expect(person.reach).toMatchObject({ linkedin: "https://www.linkedin.com/in/amara-osei-fake", email: "amara@lumenpay.example" });
  const log = await apiGet<{ entries: { verb: string; data: Record<string, unknown> }[] }>(
    request,
    account,
    `/api/log?subject=${encodeURIComponent(`candidate:${pasted!.candidate_id}`)}`,
  );
  expect(log.entries.filter((e) => e.verb === "candidate.matched").map((e) => e.data.filled)).toEqual([["linkedin", "email"]]);
});

test("a profile in a format the parser doesn't know is read by Parley instead", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request);
  await send(
    page,
    [
      "Name: Priya Natarajan",
      "Title: Senior Backend Engineer",
      "Company: Trellis Payments",
      "Location: Toronto, Ontario, Canada",
      "Skills: Go, payments, ledger",
      "LinkedIn: https://www.linkedin.com/in/priya-natarajan-ats",
    ].join("\n"),
  );
  const card = peopleCard(page, "1 new person");
  await expect(card).toBeVisible(REPLY_WAIT);
  const priya = row(card, "Priya Natarajan");
  await expect(priya).toContainText("Senior Backend Engineer at Trellis Payments");
  await expect(priya.getByLabel(FIT)).toBeVisible();
  expect((await waiting(request, account, search.id)).map((r) => r.name)).toEqual(["Priya Natarajan"]);
});

test("text that isn't a profile adds no one, and Parley says it found no profile", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request);
  await send(page, ["Here are my notes on the role", "About", "The team is small and ships weekly.", "Experience", "They want someone who has run payments systems."].join("\n"));
  await expect(lastReply(page)).toContainText("Parley couldn't find a profile in the message.", REPLY_WAIT);
  await expect(peopleCard(page)).toHaveCount(0);
  expect(await waiting(request, account, search.id)).toHaveLength(0);
});

test("a CSV with no columns Parley knows adds no one, and Parley says which columns it needs", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request);
  await attachAndSend(page, "unknown-headers.csv", "Import this.");
  await expect(lastReply(page)).toContainText("Parley couldn't find the column headings in that CSV.", REPLY_WAIT);
  await expect(lastReply(page)).toContainText("It needs a name column (or first and last name)");
  await expect(peopleCard(page)).toHaveCount(0);
  expect(await waiting(request, account, search.id)).toHaveLength(0);
});

test("a closed search refuses an import", async ({ page, request }) => {
  const { account, search } = await onStartedSearch(page, request);
  const closed = await request.patch(`${API_URL}/api/searches/${search.id}`, {
    headers: { Authorization: `Bearer ${account.token}` },
    data: { status: "closed" },
  });
  expect(closed.ok(), await closed.text()).toBe(true);
  await page.reload();
  await expect(page.getByLabel("Message Parley")).toBeVisible();
  await send(page, PROFILE);
  await expect(lastReply(page)).toContainText("This search is closed, so people can't be added or scored.", REPLY_WAIT);
  await expect(peopleCard(page)).toHaveCount(0);
  const everyone = await cardData(request, account, `people:search:${search.id}:all`);
  expect(everyone.total).toBe(0);
});
