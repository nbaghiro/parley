import { writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

import type { APIRequestContext, Locator, Page } from "@playwright/test";

import {
    expect,
    test,
    act,
    apiAs,
    ok,
    candidateRow,
    eventually,
    proposalCards,
    readyRecruiter,
    startSearch,
    expectStatus,
    openSearchMenu,
    searchOf,
    newAccount,
    openAs,
    peopleIn,
    personSheet,
    send,
    thread,
    turnOnPeopleSearch,
    type PeopleRow,
} from "./helpers";
import { must } from "../src/test/must";

/* Adding people to a live search (plan 2, M3) on the real stack, from the search's composer: a
   pasted LinkedIn profile, LinkedIn profile URLs (with and without a people search to fill them
   in), a LinkedIn "Save to PDF" profile, and CSV exports from LinkedIn Recruiter, Sales Navigator
   and the connections export. The Planner hands each to import_candidates (FakeLLM scripts that
   turn), which scores the people and shows them on a people card of everyone waiting ("N new
   people"). Then the ways an import comes to nothing: a CSV with no columns Parley knows, text
   that isn't a profile, the same person twice, and a closed search. And what credits change: a
   paste of URLs fills in only as many profiles as the search has credits for, and a CSV, which
   costs none, still imports once they're spent. A file larger than one scoring batch is scored in
   full by the search's workflow, and someone already in another search stays one person.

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

async function onStartedSearch(page: Page, request: APIRequestContext) {
    const account = await newAccount(request, "started");
    const [search] = await ok(apiAs(request, account).GET("/api/searches"));
    if (!search) throw new Error("the started account has no search");
    await openAs(page, account, `/searches/${search.id}`);
    await expect(page.getByLabel("Message Parley")).toBeVisible();
    return { account, search };
}

/** Everyone waiting in the search, read through the real API. */
async function waiting(
    request: APIRequestContext,
    account: { token: string },
    searchId: string,
): Promise<PeopleRow[]> {
    return (await peopleIn(request, account, searchId)).filter((r) => r.stage === "new");
}

async function stageOf(
    request: APIRequestContext,
    account: { token: string },
    searchId: string,
    candidateId: string,
): Promise<string> {
    return (await candidateRow(request, account, searchId, candidateId)).stage;
}

/** A people card in the thread by its title ("1 new person"), or any people card. */
function peopleCard(page: Page, title?: string) {
    return title
        ? page.getByRole("region", { name: title, exact: true })
        : page.locator('[data-card="people"]');
}

/** A row on a people card, by the person's name. */
function row(card: Locator, name: string) {
    return card
        .locator("li[data-row]")
        .filter({ has: card.page().getByRole("button", { name, exact: true }) });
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
    const sheet = personSheet(page);
    await expect(sheet.getByRole("heading", { name, level: 2 })).toBeVisible();
    return sheet.getByRole("region", { name: "How to reach them" });
}

test("a pasted LinkedIn profile is scored onto the people card, and pasting it again adds no one", async ({
    page,
    request,
}) => {
    const { account, search } = await onStartedSearch(page, request);
    await expect(page.getByLabel("Message Parley")).toHaveAttribute(
        "placeholder",
        "Ask Parley, or paste a LinkedIn profile to add someone",
    );
    await send(page, PROFILE);

    const card = peopleCard(page, "1 new person");
    await expect(card).toBeVisible(REPLY_WAIT);
    await expect(lastReply(page)).toContainText("I added 1 person.");
    const rosa = row(card, "Rosa Delgado");
    await expect(rosa).toContainText("Staff Data Engineer at Lakeview");
    await expect(rosa.getByLabel(FIT)).toBeVisible();

    const [person] = await waiting(request, account, search.id);
    expect(person).toMatchObject({ name: "Rosa Delgado", stage: "new" });
    expect(must(person).fit).not.toBeNull();
    expect(await stageOf(request, account, search.id, must(person).candidate_id)).toBe("new");

    const reach = await reachOf(page, card, "Rosa Delgado");
    await expect(reach).toContainText("Pasted profile");
    await page.keyboard.press("Escape");
    await expect(personSheet(page)).toHaveCount(0);

    // The same profile again is recognised, and the search still holds one Rosa.
    await send(page, PROFILE);
    await expect(lastReply(page)).toContainText(
        "Everyone there is already in this search, so I didn't add anyone.",
        REPLY_WAIT,
    );
    expect(await waiting(request, account, search.id)).toHaveLength(1);
});

test("an attached LinkedIn profile PDF is read, scored and labelled as a PDF", async ({
    page,
    request,
}) => {
    const { account, search } = await onStartedSearch(page, request);
    await attachAndSend(page, "linkedin-profile.pdf", "Add this person.");

    const card = peopleCard(page, "1 new person");
    await expect(card).toBeVisible(REPLY_WAIT);
    const kwabena = row(card, "Kwabena Asante");
    await expect(kwabena).toContainText("Staff Engineer, Payments at Harbourline");
    await expect(kwabena.getByLabel(FIT)).toBeVisible();
    const [person] = await waiting(request, account, search.id);
    expect(person).toMatchObject({
        name: "Kwabena Asante",
        stage: "new",
        title: "Staff Engineer, Payments",
    });

    const reach = await reachOf(page, card, "Kwabena Asante");
    await expect(reach).toContainText("LinkedIn profile PDF");
    await expect(reach).toContainText("kwabena.asante@harbourline.example");
    await expect(reach).toContainText("Found, not verified yet");
    await expect(reach.getByRole("link", { name: "Open profile" })).toHaveAttribute(
        "href",
        "https://www.linkedin.com/in/kwabena-asante-e2e",
    );
    await expect(personSheet(page).getByRole("region", { name: "Career" })).toContainText(
        "Backend Engineer, Coastal Credit Union",
    );
});

const CSV_IMPORTS = [
    {
        file: "recruiter-export.csv",
        note: "Add these people from my Recruiter project.",
        names: ["Ines Moreau", "Theo Lindqvist"],
    },
    {
        file: "sales-navigator.csv",
        note: "Here's my Sales Navigator lead list.",
        names: ["Amira Haddad", "Lukas Brandt", "Yara Silva"],
    },
] as const;

for (const { file, note, names } of CSV_IMPORTS) {
    test(`a CSV export (${file}) puts every person in it on the card, scored`, async ({
        page,
        request,
    }) => {
        const { account, search } = await onStartedSearch(page, request);
        await attachAndSend(page, file, note);

        const card = peopleCard(page, `${String(names.length)} new people`);
        await expect(card).toBeVisible(REPLY_WAIT);
        await expect(card.locator("li[data-row]")).toHaveCount(names.length);
        for (const name of names) await expect(row(card, name).getByLabel(FIT)).toBeVisible();
        const rows = await waiting(request, account, search.id);
        expect(rows.map((r) => r.name).sort()).toEqual([...names].sort());
        expect(rows.every((r) => r.stage === "new" && r.fit !== null)).toBe(true);

        await expect(await reachOf(page, card, names[0])).toContainText("LinkedIn CSV export");
    });
}

test("a connections export keeps a personal address, to be verified before anything is sent", async ({
    page,
    request,
}) => {
    const { account, search } = await onStartedSearch(page, request);
    await attachAndSend(page, "connections.csv", "Two people from my connections.");

    const card = peopleCard(page, "2 new people");
    await expect(card).toBeVisible(REPLY_WAIT);
    await expect(lastReply(page)).not.toContainText("left out");
    const rows = await waiting(request, account, search.id);
    expect(rows.map((r) => r.name).sort()).toEqual(["Ethan Moreno", "Grace Okonkwo"]);

    const reach = await reachOf(page, card, "Ethan Moreno");
    await expect(reach).toContainText("ethan.moreno@gmail.com");
    await expect(reach).toContainText("Found, not verified yet");
});

test("pasted profile URLs without a people search come in by name, to be filled in later", async ({
    page,
    request,
}) => {
    const { account, search } = await onStartedSearch(page, request);
    // The name is read from the address, without LinkedIn's random suffix.
    await send(
        page,
        "https://www.linkedin.com/in/amara-osei-4a7b2c91\nhttps://www.linkedin.com/in/jordan-blake-e2e",
    );

    const card = peopleCard(page, "2 new people");
    await expect(card).toBeVisible(REPLY_WAIT);
    await expect(row(card, "Amara Osei")).toBeVisible();
    await expect(row(card, "Jordan Blake")).toBeVisible();
    // Nothing to go on but the address, so no title yet.
    const rows = await waiting(request, account, search.id);
    expect(rows.map((r) => r.title)).toEqual(["", ""]);

    const reach = await reachOf(page, card, "Jordan Blake");
    await expect(reach).toContainText("Pasted profile");
    await expect(reach.getByRole("link", { name: "Open profile" })).toHaveAttribute(
        "href",
        "https://www.linkedin.com/in/jordan-blake-e2e",
    );
});

test("pasted profile URLs are filled in from People Data Labs", async ({ page, request }) => {
    const { account, search } = await onStartedSearch(page, request);
    await turnOnPeopleSearch(request, account);
    await send(
        page,
        "https://www.linkedin.com/in/amara-osei-fake\nhttps://www.linkedin.com/in/jordan-blake-e2e",
    );

    const card = peopleCard(page, "2 new people");
    await expect(card).toBeVisible(REPLY_WAIT);
    const amara = row(card, "Amara Osei");
    await expect(amara).toContainText("Staff Engineer, Payments at Lumen Pay");
    await expect(amara.getByLabel(FIT)).toBeVisible();
    await expect(row(card, "Jordan Blake")).toContainText(
        "Senior Software Engineer at Example Systems",
    );
    const rows = await waiting(request, account, search.id);
    expect(rows.find((r) => r.name === "Amara Osei")?.title).toBe("Staff Engineer, Payments");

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
    expect((await waiting(request, account, search.id)).map((r) => r.name)).toEqual([
        "Rosa Delgado",
    ]);
});

test("while a pasted URL is filled in, the reply says whose profile Parley is reading", async ({
    page,
    request,
}) => {
    const { account, search } = await onStartedSearch(page, request);
    // In "slow" mode the fake People Data Labs takes a couple of seconds over each lookup.
    await turnOnPeopleSearch(request, account, "slow");
    // The name comes from the address until the profile is filled in.
    await send(page, "https://www.linkedin.com/in/jordan-blake-4c2d9e10");
    const busy = thread(page).locator('article[aria-busy="true"]');
    await expect(busy.getByRole("status")).toHaveText("Filling in Jordan Blake's profile", {
        timeout: 10_000,
    });
    const card = peopleCard(page, "1 new person");
    await expect(card).toBeVisible(REPLY_WAIT);
    await expect(row(card, "Jordan Blake")).toContainText(
        "Senior Software Engineer at Example Systems",
    );
    await expect(busy).toHaveCount(0, REPLY_WAIT);
    expect((await waiting(request, account, search.id)).map((r) => r.title)).toEqual([
        "Senior Software Engineer",
    ]);
});

test("a profile pasted without a URL, then pasted as a URL, stays one person with the URL filled in", async ({
    page,
    request,
}) => {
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
    expect(must(pasted).name).toBe("Amara Osei");

    await turnOnPeopleSearch(request, account);
    await send(page, "https://www.linkedin.com/in/amara-osei-fake");
    await expect(lastReply(page)).toContainText(
        "Everyone there is already in this search, so I didn't add anyone.",
        REPLY_WAIT,
    );

    const rows = await waiting(request, account, search.id);
    expect(rows.map((r) => r.candidate_id)).toEqual([must(pasted).candidate_id]);
    const person = await ok(
        apiAs(request, account).GET("/api/people/{person_id}", {
            params: { path: { person_id: must(pasted).person_id } },
        }),
    );
    expect(person.reach).toMatchObject({
        linkedin: "https://www.linkedin.com/in/amara-osei-fake",
        email: "amara@lumenpay.example",
    });
});

test("a profile in a format the parser doesn't know is read by Parley instead", async ({
    page,
    request,
}) => {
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
    expect((await waiting(request, account, search.id)).map((r) => r.name)).toEqual([
        "Priya Natarajan",
    ]);
});

test("text that isn't a profile adds no one, and Parley says it found no profile", async ({
    page,
    request,
}) => {
    const { account, search } = await onStartedSearch(page, request);
    await send(
        page,
        [
            "Here are my notes on the role",
            "About",
            "The team is small and ships weekly.",
            "Experience",
            "They want someone who has run payments systems.",
        ].join("\n"),
    );
    await expect(lastReply(page)).toContainText(
        "Parley couldn't find a profile in the message.",
        REPLY_WAIT,
    );
    await expect(peopleCard(page)).toHaveCount(0);
    expect(await waiting(request, account, search.id)).toHaveLength(0);
});

test("a CSV with no columns Parley knows adds no one, and Parley says which columns it needs", async ({
    page,
    request,
}) => {
    const { account, search } = await onStartedSearch(page, request);
    await attachAndSend(page, "unknown-headers.csv", "Import this.");
    await expect(lastReply(page)).toContainText(
        "Parley couldn't find the column headings in that CSV.",
        REPLY_WAIT,
    );
    await expect(lastReply(page)).toContainText("It needs a name column (or first and last name)");
    await expect(peopleCard(page)).toHaveCount(0);
    expect(await waiting(request, account, search.id)).toHaveLength(0);
});

test("a search closed as cancelled from its menu refuses an import", async ({ page, request }) => {
    const { account, search } = await onStartedSearch(page, request);
    await (await openSearchMenu(page)).getByRole("button", { name: "Close" }).click();
    await page
        .getByRole("dialog", { name: "Close this search" })
        .getByRole("button", { name: "The search is cancelled" })
        .click();
    await expectStatus(page, /^Closed/);
    const closed = await searchOf(request, account, search.id);
    expect(closed).toMatchObject({ status: "closed", closed_reason: "cancelled" });
    await send(page, PROFILE);
    await expect(lastReply(page)).toContainText(
        "This search is closed, so people can't be added or scored.",
        REPLY_WAIT,
    );
    await expect(peopleCard(page)).toHaveCount(0);
    expect(await peopleIn(request, account, search.id)).toHaveLength(0);
});

test("the people card selects all or some, approves and skips them, undoes it, and works from the keyboard", async ({
    page,
    request,
}) => {
    const { account, search } = await onStartedSearch(page, request);
    await attachAndSend(page, "sales-navigator.csv", "Here's my Sales Navigator lead list.");
    await expect(peopleCard(page, "3 new people")).toBeVisible(REPLY_WAIT);
    const card = peopleCard(page).last();
    const stageOfName = async (name: string) =>
        must((await peopleIn(request, account, search.id)).find((r) => r.name === name)).stage;
    await expect(card).toContainText("0 selected");

    await card.getByRole("button", { name: "Select all" }).click();
    await expect(card).toContainText("3 selected");
    await expect(card.getByRole("checkbox", { checked: true })).toHaveCount(3);
    await card.getByRole("button", { name: "Clear selection" }).click();
    await expect(card).toContainText("0 selected");
    await expect(card.getByRole("checkbox", { checked: true })).toHaveCount(0);
    await expect(card.getByRole("button", { name: "Approve selected" })).toBeDisabled();

    // One row picked and approved, then Undo puts them back.
    await card.getByRole("checkbox", { name: "Select Amira Haddad" }).click();
    await expect(card).toContainText("1 selected");
    await card.getByRole("button", { name: "Approve selected" }).click();
    await expect(card.getByRole("status")).toHaveText("Approved 1 person.");
    await expect.poll(() => stageOfName("Amira Haddad")).toBe("approved");
    await card.getByRole("button", { name: "Undo" }).click();
    await expect(card.getByRole("status")).toHaveText("Moved 1 person back to waiting.");
    await expect.poll(() => stageOfName("Amira Haddad")).toBe("new");
    await expect(row(card, "Amira Haddad")).toBeVisible();

    // From the keyboard: J and K move between rows, X selects, S skips what's selected.
    const rows = card.locator("li[data-row]");
    await expect(rows).toHaveCount(3);
    const first = must(await rows.nth(0).getAttribute("aria-label")).split(",")[0] ?? "";
    await rows.nth(0).click({ position: { x: 4, y: 4 } });
    await expect(rows.nth(0)).toBeFocused();
    await page.keyboard.press("j");
    await expect(rows.nth(1)).toBeFocused();
    await page.keyboard.press("k");
    await expect(rows.nth(0)).toBeFocused();
    await page.keyboard.press("x");
    await expect(card.getByRole("checkbox", { name: `Select ${first}` })).toHaveAttribute(
        "aria-checked",
        "true",
    );
    await page.keyboard.press("s");
    await expect(card.getByRole("status")).toHaveText("Skipped 1 person.");
    await expect.poll(() => stageOfName(first)).toBe("skipped");

    // The rest, picked and skipped with the button.
    const left = ["Amira Haddad", "Lukas Brandt", "Yara Silva"].filter((n) => n !== first);
    for (const name of left) await card.getByRole("checkbox", { name: `Select ${name}` }).click();
    await expect(card).toContainText("2 selected");
    await card.getByRole("button", { name: "Skip selected" }).click();
    await expect(card.getByRole("status")).toHaveText("Skipped 2 people.");
    for (const name of left) await expect.poll(() => stageOfName(name)).toBe("skipped");
});

test("what the recruiter picks on a card as the reply streams in stays picked once the stored reply takes its place", async ({
    page,
    request,
}) => {
    await onStartedSearch(page, request);
    // Every thread read waits until the selection is made, so the stored reply comes after it.
    const gate: { release?: () => void } = {};
    const released = new Promise<void>((resolve) => {
        gate.release = resolve;
    });
    await page.route("**/api/turns**", async (route) => {
        await released;
        await route.continue();
    });
    await attachAndSend(page, "sales-navigator.csv", "Here's my Sales Navigator lead list.");
    const card = peopleCard(page, "3 new people");
    await expect(card).toContainText("0 selected", REPLY_WAIT);
    await expect(lastReply(page).locator("time")).toHaveCount(0);

    await card.getByRole("button", { name: "Select all" }).click();
    await expect(card).toContainText("3 selected");
    gate.release?.();

    await expect(lastReply(page).locator("time")).toBeVisible(REPLY_WAIT);
    await expect(card).toContainText("3 selected");
    await expect(card.getByRole("checkbox", { checked: true })).toHaveCount(3);
});

/** Sets the search's provider credits, as the plan card's editor does. */
async function withCredits(
    request: APIRequestContext,
    account: { token: string },
    searchId: string,
    credits: number,
) {
    await act(request, account, "set_rules", `plan:search:${searchId}`, { credits });
}

test("a person People Data Labs gives a personal and a work address shows the personal one first", async ({
    page,
    request,
}) => {
    const { account } = await onStartedSearch(page, request);
    await turnOnPeopleSearch(request, account);
    await send(page, "https://www.linkedin.com/in/lucas-bergeron-fake");
    const card = peopleCard(page, "1 new person");
    await expect(card).toBeVisible(REPLY_WAIT);
    const reach = await reachOf(page, card, "Lucas Bergeron");
    await expect(reach).toContainText(
        /lucas\.bergeron@personal\.example.*Personal, used first.*lucas@brightledger\.example.*Work/,
    );
});

test("pasted profile URLs fill in only as many profiles as the search's credits allow, then ask to raise them", async ({
    page,
    request,
}) => {
    const { account, search } = await onStartedSearch(page, request);
    await turnOnPeopleSearch(request, account);
    await withCredits(request, account, search.id, 2);
    const names = ["Ada Quinn", "Ben Ruiz", "Cleo Santos", "Dev Tran"];
    await send(
        page,
        names
            .map((n) => `https://www.linkedin.com/in/${n.toLowerCase().replace(" ", "-")}-e2e`)
            .join("\n"),
    );

    const card = peopleCard(page, "4 new people");
    await expect(card).toBeVisible(REPLY_WAIT);
    await expect(lastReply(page)).toContainText(
        "This search ran out of provider credits after filling in 2 people, so 2 people are added without a profile.",
    );
    await expect(card.locator("li[data-row]", { hasText: "Senior Software Engineer" })).toHaveCount(
        2,
    );
    await expect(proposalCards(lastReply(page))).toContainText("has used its 2 provider credits");
    const rows = await waiting(request, account, search.id);
    expect(rows.map((r) => r.title).sort()).toEqual([
        "",
        "",
        "Senior Software Engineer",
        "Senior Software Engineer",
    ]);
});

test("a search out of provider credits still imports a CSV, which costs none", async ({
    page,
    request,
}) => {
    const { account, search } = await onStartedSearch(page, request);
    await withCredits(request, account, search.id, 0);
    await attachAndSend(page, "sales-navigator.csv", "Here's my Sales Navigator lead list.");
    const card = peopleCard(page, "3 new people");
    await expect(card).toBeVisible(REPLY_WAIT);
    await expect(lastReply(page)).not.toContainText("couldn't");
    const rows = await waiting(request, account, search.id);
    expect(rows.map((r) => r.name).sort()).toEqual(["Amira Haddad", "Lukas Brandt", "Yara Silva"]);
    expect(rows.every((r) => r.fit !== null)).toBe(true);
});

test("a CSV of sixty people is scored in full, and Parley says which rows it skipped", async ({
    page,
    request,
}, testInfo) => {
    test.slow();
    // A started search has its workflow, which scores whoever the import leaves waiting.
    const { account, search } = await readyRecruiter(request);
    await turnOnPeopleSearch(request, account, "off");
    await startSearch(request, account, search.id);
    const lines = ["First Name,Last Name,Title,Company"];
    for (let n = 1; n <= 60; n++)
        lines.push(`Person,Number${String(n)},Backend Engineer,Firm ${String(n)}`);
    lines.splice(3, 0, ",,Backend Engineer,Nameless Inc");
    lines.push("Person,Number7,Backend Engineer,Firm 7");
    const file = testInfo.outputPath("sixty-people.csv");
    await writeFile(file, lines.join("\n"));

    await openAs(page, account, `/searches/${search.id}`);
    await page.getByTestId("attach-input").setInputFiles(file);
    await expect(page.getByRole("list", { name: "Attached files" })).toContainText(
        "sixty-people.csv",
    );
    await send(page, "Sixty people from my network.");
    await expect(peopleCard(page, "60 new people")).toBeVisible(REPLY_WAIT);
    await expect(lastReply(page)).toContainText("I added 60 people.");
    await expect(lastReply(page)).toContainText("Row 4 has no name, so it was skipped.");
    await expect(lastReply(page)).toContainText(
        "1 row repeats someone listed earlier in the file, so each person was read once.",
    );
    const rows = await eventually(
        () => peopleIn(request, account, search.id),
        (all) => all.length === 60 && all.every((r) => r.fit !== null),
        60_000,
        "everyone in the file scored",
    );
    expect(new Set(rows.map((r) => r.name)).size).toBe(60);
});

test("someone already in another search is added to this one as the same person", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "active");
    const searches = await ok(apiAs(request, account).GET("/api/searches"));
    const designer = must(searches.find((s) => s.title === "Staff Product Designer"));
    await openAs(page, account, `/searches/${designer.id}`);
    await send(page, "https://www.linkedin.com/in/victor-lim");

    // The card lists everyone waiting in the search: Victor and the two already there.
    const card = peopleCard(page, "3 new people");
    await expect(card).toBeVisible(REPLY_WAIT);
    await expect(row(card, "Victor Lim")).toBeVisible();
    const victor = (await peopleIn(request, account)).filter((r) => r.name === "Victor Lim");
    expect(victor.map((r) => r.search_title).sort()).toEqual([
        "Senior Backend Engineer, Payments",
        "Staff Product Designer",
    ]);
    expect(new Set(victor.map((r) => r.person_id)).size).toBe(1);
});
