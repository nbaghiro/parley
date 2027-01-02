import {
    expect,
    test,
    apiAs,
    ok,
    parleyTurns,
    candidateRow,
    closeSearchMenu,
    contactedCandidate,
    newAccount,
    openAs,
    openDecisions,
    openSearchMenu,
    peopleIn,
    personSheet,
    readyRecruiter,
    replied,
    searchOf,
    send,
    sidebar,
    sourced,
    turnsOf,
    expectStatus,
    firstName,
    planCard,
    sentTo,
    waitForSent,
    proposalCards,
    thread,
} from "./helpers";
import { must } from "../src/test/helpers";

/* Chat with Parley (FakeLLM's Planner) runs on the full context the API builds for each turn:
   the thread's earlier turns and the search's subject (brief, rules, pipeline by stage, open
   decisions). What it's asked to do has the same effect as the buttons: approving people,
   changing the autonomy level, pausing a search from Today. A change it only suggests waits on
   a card until the recruiter accepts it. */

test("in a search's thread Parley answers from earlier turns and the pipeline, approves the top five and switches to Autopilot", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, {
        autonomy: "intros",
        target: 20,
        line: 50,
    });
    await sourced(request, account, search.id, 5);

    await openAs(page, account);
    await sidebar(page)
        .getByRole("navigation", { name: "Searches" })
        .getByRole("link", { name: search.title })
        .click();
    const latest = () => parleyTurns(page).last();

    // An earlier turn: the description the recruiter pasted when the search was drafted.
    await send(page, "What did I ask you earlier?");
    await replied(page);
    await expect(latest()).toContainText('Earlier you asked: "Senior Backend Engineer, Payments.');

    // Pipeline facts, from the context and not a tool.
    const people = await peopleIn(request, account, search.id);
    await send(page, "How many people are in this search?");
    await replied(page);
    await expect(latest()).toContainText(
        `There are ${String(people.length)} people in this search:`,
    );

    // "Approve the top five": five person decisions answered, each starting a CandidateWorkflow.
    const before = (await openDecisions(request, account, { kind: "person", search: search.id }))
        .length;
    await send(page, "Approve the top five");
    await replied(page);
    await expect
        .poll(
            async () =>
                (await peopleIn(request, account, search.id)).filter((r) => r.stage === "approved")
                    .length,
        )
        .toBe(5);
    expect(
        (await openDecisions(request, account, { kind: "person", search: search.id })).length,
    ).toBe(before - 5);

    // "Switch this search to autopilot": the search's own rules change, and the header follows.
    await send(page, "Switch this search to autopilot");
    await replied(page);
    await expect
        .poll(async () => (await searchOf(request, account, search.id)).rules.autonomy)
        .toBe("autopilot");
    await expect((await openSearchMenu(page)).getByLabel("Autonomy for this search")).toHaveValue(
        "autopilot",
    );
    await closeSearchMenu(page);
});

test("from Today, pausing the design search pauses it and says so in its own thread", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "active");
    const searches = await ok(apiAs(request, account).GET("/api/searches"));
    const design = must(searches.find((s) => s.title === "Staff Product Designer"));
    const designLink = sidebar(page)
        .getByRole("navigation", { name: "Searches" })
        .getByRole("link", { name: design.title });

    // The design search starts paused; the recruiter resumes it from its menu first.
    await openAs(page, account);
    await designLink.click();
    await expectStatus(page, /^Paused/);
    await (await openSearchMenu(page)).getByRole("button", { name: "Resume" }).click();
    await expectStatus(page, /^Running/);
    expect((await searchOf(request, account, design.id)).status).toBe("running");

    await sidebar(page).getByRole("link", { name: "Today", exact: true }).click();
    await send(page, "Pause the design search");
    await replied(page);
    await expect
        .poll(async () => (await searchOf(request, account, design.id)).status)
        .toBe("paused");
    await expect(parleyTurns(page).last()).toContainText(/paused/i);

    // The search's thread stays a full history: one update says it was asked from Today.
    const updates = (await turnsOf(request, account, design.id)).filter((t) => t.kind === "update");
    expect(updates.some((t) => t.body.startsWith("Asked from Today"))).toBe(true);
    await designLink.click();
    await expect(parleyTurns(page, "update").filter({ hasText: "Asked from Today" })).toBeVisible();
    await expectStatus(page, /^Paused/);
});

test("a reply written in another tab or across a reload shows up in full without reloading again", async ({
    page,
    context,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request);
    await openAs(page, account, `/searches/${search.id}`);
    const other = await context.newPage();
    await other.goto(`/searches/${search.id}`);
    await expect(parleyTurns(other).first()).toBeVisible();
    const shown = await parleyTurns(other).count();

    // A draft: the other tab gets Parley's reply, words and plan card, as it's stored.
    await send(page, "Raise the fit line to 60 simulate a slow reply");
    await replied(page);
    await expect(parleyTurns(other)).toHaveCount(shown + 1);
    const arrived = parleyTurns(other).last();
    await expect(arrived).toContainText("Done. I updated the line section.");
    await expect(arrived.getByRole("region", { name: `Plan: ${search.title}` })).toBeVisible();
    await other.close();

    // Reloading while Parley is still replying shows its turn, which fills in once it's done.
    await send(page, "Raise the fit line to 65 simulate a slow reply");
    await expect(thread(page).locator('article[aria-busy="true"]')).toBeVisible();
    await page.reload();
    const last = parleyTurns(page).last();
    await expect(last).toContainText("Done. I updated the line section.", { timeout: 20_000 });
    await expect(last.getByRole("region", { name: `Plan: ${search.title}` })).toBeVisible();
    expect((await searchOf(request, account, search.id)).brief.line.value).toBe(65);
});

test("a reply that fails says so once, the failed turn stays after a reload, and asking again works", async ({
    page,
    request,
}) => {
    const { account, search } = await readyRecruiter(request);
    await openAs(page, account, `/searches/${search.id}`);
    const failed =
        "Parley couldn't finish this reply. Your message is saved, so you can try again.";

    // Reading the thread after the reply waits a moment (the real API answers), so the streamed
    // failure can be read before the stored turn takes its place.
    await page.route("**/api/turns**", async (route) => {
        await new Promise((done) => setTimeout(done, 1500));
        await route.continue();
    });
    await send(page, "Please simulate an error now");
    await expect(thread(page).getByRole("alert")).toHaveText(failed);
    await replied(page);
    await page.unrouteAll({ behavior: "wait" });
    await expect(parleyTurns(page).last()).toContainText(failed);
    await expect(page.getByText("Parley couldn't finish that reply")).toHaveCount(0);

    await page.reload();
    await expect(parleyTurns(page).last()).toContainText(failed);

    await send(page, "Raise the fit line to 85");
    await replied(page);
    await expect(
        planCard(page, search.title).last().getByRole("region", { name: "Fit line", exact: true }),
    ).toContainText("85");
    expect((await searchOf(request, account, search.id)).brief.line.value).toBe(85);
});

test("a guidance line sent from Today is added to the search's guidance, keeping what's there", async ({
    page,
    request,
}) => {
    const { account, search } = await readyRecruiter(request);
    await openAs(page, account, `/searches/${search.id}`);
    await send(page, "Never mention the salary range.");
    await replied(page);
    const before = (await searchOf(request, account, search.id)).brief.guidance.value;
    expect(before).toContain("Never mention the salary range.");

    await sidebar(page).getByRole("link", { name: "Today", exact: true }).click();
    await send(page, "Always lead with the team for the payments search.");
    await replied(page);
    await expect(parleyTurns(page).last()).toContainText("I've added that to the plan's guidance");
    expect((await searchOf(request, account, search.id)).brief.guidance.value).toEqual([
        ...before,
        "Always lead with the team for the payments search.",
    ]);

    await sidebar(page)
        .getByRole("navigation", { name: "Searches" })
        .getByRole("link", { name: search.title })
        .click();
    await expect(parleyTurns(page, "update").filter({ hasText: "Asked from Today" })).toBeVisible();
});

test("a plan change Parley suggests in chat waits on a card, and Accept applies it to the plan", async ({
    page,
    request,
}) => {
    const { account, search } = await readyRecruiter(request);
    await openAs(page, account);
    await sidebar(page)
        .getByRole("navigation", { name: "Searches" })
        .getByRole("link", { name: search.title })
        .click();

    await send(page, "Suggest a target of 12");
    await replied(page);
    await expect(parleyTurns(page).last()).toContainText(
        "I've suggested a target of 12. Accept it on the card to apply it.",
    );
    const card = proposalCards(page).last();
    await expect(card).toContainText("People in outreach: 12");
    // Nothing changes until the recruiter answers.
    expect((await searchOf(request, account, search.id)).rules.target).toBe(5);

    await card.getByRole("button", { name: "Accept" }).click();
    await expect(card.getByRole("button", { name: "Accept" })).toHaveCount(0);
    // A fresh load of the plan shows the new target.
    await page.goto(`/searches/${search.id}?view=plan`);
    const target = planCard(page, search.title).getByRole("region", {
        name: "In outreach",
        exact: true,
    });
    await expect(target).toContainText("12");
    expect((await searchOf(request, account, search.id)).rules.target).toBe(12);
});

test("pausing a person by name in a search's thread pauses only them, and resuming them by name lifts it", async ({
    page,
    request,
}) => {
    test.slow();
    const c = await contactedCandidate(request);
    const first = must(c.name.split(" ")[0]);
    await openAs(page, c.account);
    await sidebar(page)
        .getByRole("navigation", { name: "Searches" })
        .getByRole("link", { name: c.search.title })
        .click();

    await send(page, `pause ${first}`);
    await replied(page);
    await expect(parleyTurns(page).last()).toContainText(
        `Paused ${first}. Nothing goes to them until you resume them.`,
    );
    await expectStatus(page, /^Running/);
    await sidebar(page).getByRole("link", { name: "People", exact: true }).click();
    await page
        .getByRole("list", { name: "People" })
        .getByRole("button", { name: new RegExp(`^${c.name}`) })
        .click();
    const sheet = personSheet(page);
    await expect(sheet.getByTestId("next-step")).toContainText(/^Paused\./);
    expect((await candidateRow(request, c.account, c.search.id, c.candidateId)).paused).toBe(true);
    await page.keyboard.press("Escape");

    await sidebar(page)
        .getByRole("navigation", { name: "Searches" })
        .getByRole("link", { name: c.search.title })
        .click();
    await send(page, `resume ${first}`);
    await replied(page);
    await expect(parleyTurns(page).last()).toContainText(`Resumed ${first}.`);
    await expect
        .poll(
            async () => (await candidateRow(request, c.account, c.search.id, c.candidateId)).paused,
        )
        .toBe(false);
});

// The follow-up is two months out, so only Send now can bring it forward during the test.
const FAR_FOLLOW_UP = [
    { day: 0, channel: "email" as const, label: "Intro" },
    { day: 60, channel: "email" as const, label: "Follow-up" },
];

test("asking chat to send the follow-up now sends it, as Send now on the sheet does", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, name } = await contactedCandidate(request, {
        sequence: FAR_FOLLOW_UP,
    });
    await openAs(page, account, `/searches/${search.id}`);
    await send(page, `Send the follow-up to ${name} now`);
    await replied(page);
    await expect(parleyTurns(page).last()).toContainText(`Sending it to ${firstName(name)} now.`);
    const [followUp] = await waitForSent(request, account, candidateId, 2);
    expect(must(followUp).text).toContain("follow up");

    await page.goto(`/people?candidate=${candidateId}`);
    await expect(personSheet(page).getByTestId("next-step")).not.toContainText("Follow-up");
});

test("asking chat to send now at the daily limit says when it goes and sends nothing", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, name } = await contactedCandidate(request, {
        sequence: FAR_FOLLOW_UP,
        dailyLimit: 1,
    });
    await openAs(page, account, `/searches/${search.id}`);
    await send(page, `Send the follow-up to ${name} now`);
    await replied(page);
    await expect(parleyTurns(page).last()).toContainText(
        "You've reached today's limit of 1 email, so this goes tomorrow.",
    );
    expect(await sentTo(request, account, candidateId)).toHaveLength(1);
});
