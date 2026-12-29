import { expect, test, type APIRequestContext } from "@playwright/test";

import {
    activityOf,
    contactedCandidate,
    eventually,
    openAs,
    openDecisions,
    planCard,
    proposalCards,
    readyRecruiter,
    resolve,
    runDay,
    searchOf,
    sourced,
    todayHeading,
    turnsOf,
} from "./helpers";
import { must } from "../src/test/must";

/* The recruiter's day, run by DayWorkflow from its Temporal schedule (triggered here through
   POST /api/dev/day rather than waiting for `brief_at`): the morning brief on Today, the daily
   digest email, and a rubric suggestion when the recruiter has skipped most of the people a
   search proposed. A suggestion changes nothing until it's accepted. */

test("the day's run writes the morning brief on Today and emails the digest", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { target: 20 });
    await sourced(request, account, search.id, 2);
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
    await page.goto("/activity");
    await expect(page.getByRole("main")).toContainText("Emailed you the daily digest");
    await expect(page.getByRole("main")).toContainText("Wrote the morning brief");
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

    await openAs(page, account, "/needs?tab=proposals");
    const card = proposalCards(page).first();
    await expect(card).toContainText(
        /You skipped 9 of the last 9 people Parley proposed\. A fit line of 55/,
    );
    await card.getByRole("button", { name: "Accept" }).click();
    await expect
        .poll(async () => (await searchOf(request, account, search.id)).brief.line.value)
        .toBe(55);

    // The plan shows the new line, and the suggestion is in the search's thread too.
    await page.goto(`/searches/${search.id}?view=plan`);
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
    await openAs(page, account, `/searches/${search.id}`);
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

    await openAs(page, account, "/needs?tab=proposals");
    const card = proposalCards(page).first();
    await expect(card).toContainText("No replies in 7 days after 1 email.");
    await card.getByRole("button", { name: "Accept" }).click();
    await expect
        .poll(async () => (await searchOf(request, account, search.id)).brief.line.value)
        .toBe(75);
});
