import {
    expect,
    test,
    apiAs,
    ok,
    parleyTurns,
    closeSearchMenu,
    newAccount,
    openAs,
    openDecisions,
    openSearchMenu,
    peopleIn,
    readyRecruiter,
    replied,
    searchOf,
    send,
    sidebar,
    sourced,
    turnsOf,
    expectStatus,
} from "./helpers";
import { must } from "../src/test/must";

/* Chat with Parley (FakeLLM's Planner) runs on the full context the API builds for each turn:
   the thread's earlier turns and the search's subject (brief, rules, pipeline by stage, open
   decisions). What it's asked to do has the same effect as the buttons: approving people,
   changing the autonomy level, pausing a search from Today. */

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
