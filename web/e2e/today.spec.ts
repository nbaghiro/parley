import type { APIRequestContext, Page } from "@playwright/test";

import {
    expect,
    test,
    activityOf,
    contactedCandidate,
    eventually,
    gmailSent,
    newAccount,
    openAs,
    openDecisions,
    openSearchMenu,
    planCard,
    proposalCards,
    readyRecruiter,
    resolve,
    runDay,
    searchOf,
    sidebar,
    signedInAt,
    sourced,
    todayHeading,
    turnsOf,
    expectStatus,
    JOB_DESCRIPTION,
    JOB_TITLE,
    parleyTurns,
    replied,
    searchesOf,
    send,
} from "./helpers";
import { must } from "../src/test/helpers";

/* Today, and the recruiter's day run by DayWorkflow from its Temporal schedule (triggered here
   through POST /api/dev/day rather than waiting for `brief_at`): where Today's cards and
   shortcut lead, the morning brief, the daily digest email, and a rubric suggestion when the
   recruiter has skipped most of the people a search proposed. A suggestion changes nothing
   until it's accepted. */

/** The Needs you tab each line of Today's needs card opens (cards/needs.ts, lib/needs.ts). */
const NEED_TABS: Record<string, string> = {
    handoffs: "Handed to you",
    replies: "Replies",
    drafts: "Messages",
    people: "People",
    proposals: "Suggestions",
    connections: "Connections",
};

async function backToToday(page: Page, name: string): Promise<void> {
    await sidebar(page).getByRole("link", { name: "Today", exact: true }).click();
    await expect(todayHeading(page, name)).toBeVisible();
}

test("/ puts the cursor in Today's composer from anywhere outside a field", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "active");
    const composer = page.getByLabel("Message Parley");
    await todayHeading(page, account.name).click();
    await expect(composer).not.toBeFocused();
    await page.keyboard.press("/");
    await expect(composer).toBeFocused();
    await expect(composer).toHaveValue("");
    // In the composer, "/" is just typed.
    await page.keyboard.press("/");
    await expect(composer).toHaveValue("/");
});

test("Today's needs card: Start review opens Needs you, and each line opens its own tab", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "active");
    await expect(todayHeading(page, account.name)).toBeVisible();
    const card = page.locator('[data-card="needs"]');
    await card.getByRole("button", { name: "Start review" }).click();
    await expect(page).toHaveURL(/\/needs$/);
    await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();
    await expect(
        page.getByRole("tablist", { name: "Kinds" }).getByRole("tab", { selected: true }),
    ).toHaveText(/^All/);

    await backToToday(page, account.name);
    const lines = card.locator("li[data-need-line]");
    await expect(lines.first()).toBeVisible();
    const keys = await lines.evaluateAll((els) =>
        els.map((el) => el.getAttribute("data-need-line") ?? ""),
    );
    expect(keys.length, "the active demo stage has more than one kind waiting").toBeGreaterThan(1);
    for (const key of keys) {
        const line = card.locator(`li[data-need-line="${key}"]`);
        const label = (await line.getByRole("button").getAttribute("aria-label")) ?? "";
        expect(label).toMatch(/^Open /);
        await line.getByRole("button", { name: label }).click();
        await expect(page).toHaveURL(new RegExp(`/needs\\?tab=${key}$`));
        await expect(
            page.getByRole("tablist", { name: "Kinds" }).getByRole("tab", { selected: true }),
        ).toHaveText(new RegExp(`^${must(NEED_TABS[key])}`));
        await backToToday(page, account.name);
    }
});

test("This week lists each search, and a search's row opens it", async ({ page, request }) => {
    const account = await newAccount(request, "active");
    await openAs(page, account);
    await expect(todayHeading(page, account.name)).toBeVisible();
    await page.getByRole("button", { name: "This week" }).click();
    const week = page.getByRole("dialog", { name: "This week" });
    const pipeline = week.locator('[data-card="stats"]');
    await expect(pipeline).toBeVisible();
    const rows = pipeline.getByRole("row").filter({ has: page.getByRole("link") });
    await expect(rows.first()).toBeVisible();
    const title = must(await rows.first().getByRole("link").textContent());

    // The row itself takes the click, not only the title's link.
    await rows.first().getByRole("cell").nth(1).click();
    await expect(page).toHaveURL(/\/searches\/[^/?]+$/);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);

    await backToToday(page, account.name);
    await page.getByRole("button", { name: "This week" }).click();
    const second = rows.nth(1);
    const other = must(await second.getByRole("link").textContent());
    await second.getByRole("link").click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(other);
});

test("the day's run writes the morning brief on Today and emails the digest", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { target: 20 });
    await sourced(request, account, search.id, 2);
    // The round has finished proposing, so the digest counts everyone it proposed.
    await eventually(
        () => turnsOf(request, account, search.id),
        (turns) => turns.some((t) => t.kind === "update" && t.body.includes("above your line")),
        60_000,
        "the round's update",
    );
    await openAs(page, account, "/");
    await expect(todayHeading(page, account.name)).toBeVisible();

    await runDay(request, account);
    const brief = await eventually(
        () => turnsOf(request, account, null),
        (turns) => turns.some((t) => t.kind === "update" && t.body.trim() !== ""),
        30_000,
        "the morning brief",
    );
    const body = must(brief.find((t) => t.kind === "update")).body.trim();
    // Today reads its thread every ten seconds, so the brief shows without a reload.
    await expect(page.getByTestId("today-summary")).toContainText(
        must(body.split("\n")[0]).slice(0, 40),
        { timeout: 20_000 },
    );

    await eventually(
        () => activityOf(request, account),
        (rows) => rows.some((r) => r.text === "Emailed you the daily digest"),
        20_000,
        "the digest",
    );
    await sidebar(page).getByRole("link", { name: "Activity", exact: true }).click();
    await expect(page.getByRole("main")).toContainText("Emailed you the daily digest");
    await expect(page.getByRole("main")).toContainText("Wrote the morning brief");

    // The digest itself, as it arrives: to the recruiter, one per day, with the counts Needs
    // you shows and a link that opens Parley.
    const digests = (await gmailSent(request, account)).filter(
        (e) => e.candidate_id === null && e.subject.startsWith("Parley, "),
    );
    expect(digests).toHaveLength(1);
    const digest = must(digests[0]);
    expect(digest.to).toBe(account.email);
    expect(digest.subject).toMatch(/^Parley, [A-Z][a-z]+day \d{1,2} [A-Z][a-z]+$/);
    expect(digest.text).toContain(`${search.title}: 0 contacted, 0 replied`);
    const toReview = Number(must(/^People to review: (\d+)$/m.exec(digest.text))[1]);
    expect(toReview).toBeGreaterThanOrEqual(2);
    const link = must(/^Open Parley: (\S+)$/m.exec(digest.text))[1];
    await page.goto(must(link));
    await expect(todayHeading(page, account.name)).toBeVisible();
    await sidebar(page)
        .getByRole("link", { name: /^Needs you/ })
        .click();
    await expect(
        page.getByRole("tablist", { name: "Kinds" }).getByRole("tab", { name: /^People/ }),
    ).toHaveText(`People${String(toReview)}`);
});

/** A search where the recruiter skipped nine of the people proposed, and the day's run has
    suggested a higher fit line. */
async function skippedMost(request: APIRequestContext) {
    const { account, search } = await readyRecruiter(request, { target: 20, line: 50 });
    const asked = await sourced(request, account, search.id, 9);
    for (const d of asked.slice(0, 9)) await resolve(request, account, d.id, "skip");
    await runDay(request, account);
    const [proposal] = await eventually(
        () => openDecisions(request, account, { kind: "proposal", search: search.id }),
        (open) => open.length > 0,
        30_000,
        "the rubric suggestion",
    );
    return { account, search, proposal: must(proposal) };
}

test("skipping most proposed people brings a suggestion to raise the fit line; Accept changes it", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await skippedMost(request);

    await openAs(page, account);
    await sidebar(page)
        .getByRole("link", { name: /^Needs you/ })
        .click();
    await page
        .getByRole("tablist", { name: "Kinds" })
        .getByRole("tab", { name: /^Suggestions/ })
        .click();
    const card = proposalCards(page).first();
    await expect(card).toContainText(
        /You skipped 9 of the last 9 people Parley proposed\. A fit line of 55/,
    );
    await card.getByRole("button", { name: "Accept" }).click();
    await expect
        .poll(async () => (await searchOf(request, account, search.id)).brief.line.value)
        .toBe(55);

    // The plan shows the new line, and the suggestion is in the search's thread too.
    await sidebar(page).getByRole("link", { name: search.title }).click();
    await (
        await openSearchMenu(page)
    )
        .getByRole("tablist", { name: "View" })
        .getByRole("tab", { name: "Plan" })
        .click();
    await expect(
        planCard(page, search.title).getByRole("region", { name: "Fit line", exact: true }),
    ).toContainText("55");
    expect(
        (await turnsOf(request, account, search.id)).some(
            (t) => t.kind === "update" && t.cards.some((c) => c.type === "proposal"),
        ),
    ).toBe(true);
});

test("Dismiss leaves the fit line as it was", async ({ page, request }) => {
    test.slow();
    const { account, search } = await skippedMost(request);
    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: search.title }).click();
    const card = proposalCards(page).last();
    await expect(card).toBeVisible({ timeout: 15_000 });
    await card.getByRole("button", { name: "Dismiss" }).click();
    await expect
        .poll(async () => (await openDecisions(request, account, { kind: "proposal" })).length)
        .toBe(0);
    expect((await searchOf(request, account, search.id)).brief.line.value).toBe(50);
});

test("a search with no replies for a week brings a suggestion to lower the fit line", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await contactedCandidate(request, { line: 80 });
    // Seven sequence days are 42 seconds here; the day's run is asked until it sees them pass.
    const [proposal] = await eventually(
        async () => {
            await runDay(request, account);
            return openDecisions(request, account, { kind: "proposal", search: search.id });
        },
        (open) => open.length > 0,
        120_000,
        "the quiet-search suggestion",
    );
    expect(must(proposal).text).toContain("No replies in 7 days after 1 email.");

    await openAs(page, account);
    await sidebar(page)
        .getByRole("link", { name: /^Needs you/ })
        .click();
    await page
        .getByRole("tablist", { name: "Kinds" })
        .getByRole("tab", { name: /^Suggestions/ })
        .click();
    const card = proposalCards(page).first();
    await expect(card).toContainText("No replies in 7 days after 1 email.");
    await card.getByRole("button", { name: "Accept" }).click();
    await expect
        .poll(async () => (await searchOf(request, account, search.id)).brief.line.value)
        .toBe(75);
});

test("a description pasted on Today becomes a draft search whose own thread opens on its plan, and it starts there", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new");
    await send(page, JOB_DESCRIPTION);
    await expect(planCard(page, JOB_TITLE)).toBeVisible({ timeout: 20_000 });
    await replied(page);
    // The first send turns the greeting into the conversation, and the caret stays in the composer.
    await expect(page.getByLabel("Message Parley")).toBeFocused();

    const link = sidebar(page)
        .getByRole("navigation", { name: "Searches" })
        .getByRole("link", { name: JOB_TITLE });
    await link.click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(JOB_TITLE);
    await expectStatus(page, /^Draft/);
    const opening = parleyTurns(page, "update").first();
    await expect(opening).toContainText(
        `I wrote this plan for ${JOB_TITLE} from the description you pasted on Today.`,
    );
    const card = opening.getByRole("region", { name: `Plan: ${JOB_TITLE}`, exact: true });
    await card.getByRole("button", { name: "Start search" }).click();
    await expectStatus(page, /^Running/);
    const [search] = await searchesOf(request, account);
    expect(must(search).status).toBe("running");
});

test("a new account's Today lists what's left to set up, ticks each step off, and goes once they're all done", async ({
    page,
    request,
}) => {
    test.slow();
    const account = await signedInAt(page, request, "new");
    const setup = page.getByRole("region", { name: "Get set up" });
    await expect(setup).toContainText("0 of 3 done");
    const step = (name: string) => setup.getByRole("listitem").filter({ hasText: name });
    await expect(step("Connect Gmail")).toContainText("to do");

    // Each step links to where it's done.
    await setup.getByRole("link", { name: "Connect Gmail" }).click();
    await expect(page).toHaveURL(/\/settings#email$/);
    await page
        .getByRole("region", { name: "Gmail" })
        .getByRole("button", { name: "Connect Gmail" })
        .click();
    await expect(
        page.getByRole("region", { name: "Gmail" }).getByTestId("gmail-status"),
    ).toHaveText(/^Connected/, { timeout: 15_000 });

    await sidebar(page).getByRole("link", { name: "Today", exact: true }).click();
    await expect(setup).toContainText("1 of 3 done");
    await expect(step("Connect Gmail")).toContainText("done");
    await setup.getByRole("link", { name: "Add a postal address" }).click();
    await expect(page).toHaveURL(/\/settings#email-footer$/);
    await page.getByLabel("Postal address").fill("100 King St W, Toronto ON");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your settings are saved." }),
    ).toBeVisible();

    await sidebar(page).getByRole("link", { name: "Today", exact: true }).click();
    await expect(setup).toContainText("2 of 3 done");
    await setup.getByRole("link", { name: "Start a search" }).click();
    await expect(page).toHaveURL(/\/new$/);
    await send(page, JOB_DESCRIPTION, "Job description");
    await expect(page).toHaveURL(/\/searches\/[^/?]+$/);
    await expect(planCard(page, JOB_TITLE).first()).toBeVisible({ timeout: 20_000 });
    await replied(page);

    // A drafted plan isn't a started search: the step now leads to the plan.
    await sidebar(page).getByRole("link", { name: "Today", exact: true }).click();
    await expect(setup).toContainText("2 of 3 done");
    await expect(step("Start a search")).toContainText("Press Start on it");
    await setup.getByRole("link", { name: "Start a search" }).click();
    await planCard(page, JOB_TITLE).first().getByRole("button", { name: "Start search" }).click();
    await expectStatus(page, /^Running/);

    await sidebar(page).getByRole("link", { name: "Today", exact: true }).click();
    await expect(todayHeading(page, account.name)).toBeVisible();
    await expect(page.getByTestId("today-summary")).not.toBeEmpty();
    await expect(setup).toHaveCount(0);
});
