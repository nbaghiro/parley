import {
    expect,
    test,
    activityOf,
    contactedCandidate,
    draftCard,
    eventually,
    firstName,
    messagesOf,
    openAs,
    sidebar,
    parleyTurns,
    personCard,
    readyRecruiter,
    replied,
    resolve,
    searchOf,
    send,
    sentTo,
    sourced,
    expectStatus,
    planCard,
    turnsOf,
    waitForDecisions,
    waitForCandidate,
    waitsOnRecruiter,
} from "./helpers";
import { must } from "../src/test/helpers";

/* More of what the recruiter asks Parley in a search's thread (FakeLLM's Planner,
   api/app/agents/fake.py): find more people like someone, rewrite a draft, what happened with a
   person, and a standing instruction for the guidance, which the Guard then holds Parley to. */

test("Find more people like someone adds their title to the criteria and runs another round", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, {
        autonomy: "intros",
        target: 20,
        line: 50,
    });
    const [first] = await sourced(request, account, search.id, 2);
    const rounds = (await turnsOf(request, account, search.id)).filter(
        (t) => t.kind === "update",
    ).length;

    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: search.title }).click();
    await send(page, `Find more people like ${must(first).person_name}`);
    await replied(page);
    await expect(parleyTurns(page).last()).toContainText(
        "I've asked the search to look for more people",
    );
    expect(
        (await searchOf(request, account, search.id)).brief.criteria.value.nice.length,
    ).toBeGreaterThan(0);
    await eventually(
        () => turnsOf(request, account, search.id),
        (turns) => turns.filter((t) => t.kind === "update").length > rounds,
        45_000,
        "another sourcing round",
    );
});

test("Make the intro shorter rewrites the waiting draft, which still waits for approval", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros" });
    const person = must((await sourced(request, account, search.id))[0]);
    const candidate = must(person.candidate_id);
    await resolve(request, account, person.id, "approve");
    await waitForDecisions(request, account, "message", 1, { candidate });
    const intro = async () =>
        must(
            (await messagesOf(request, account, candidate)).find((m) => m.key === "step:0"),
            "the intro",
        );
    const before = await intro();

    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: search.title }).click();
    await send(page, `Make the intro to ${person.person_name} shorter`);
    await replied(page);
    await expect(parleyTurns(page).last()).toContainText(
        `I've rewritten the draft to ${firstName(person.person_name)}`,
    );
    const after = await intro();
    expect(after.id).toBe(before.id);
    expect(after.status).toBe("draft");
    expect(after.body).not.toBe(before.body);
    expect((await waitForDecisions(request, account, "message", 1, { candidate })).length).toBe(1);
});

test("What happened with someone answers from their timeline, with their card", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, name } = await contactedCandidate(request);
    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: search.title }).click();
    await send(page, `What happened with ${name}?`);
    await replied(page);
    const answer = parleyTurns(page).last();
    await expect(answer).toContainText(
        `${firstName(name)} is contacted. 1 message has gone to them.`,
    );
    await expect(personCard(answer, name)).toBeVisible();
});

test("a guidance line from chat is kept, and the Guard holds an Autopilot intro that breaks it", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "autopilot" });
    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: search.title }).click();
    await send(page, "Never mention hiring.");
    await replied(page);
    await expect(parleyTurns(page).last()).toContainText("I've added that to the plan's guidance");
    expect((await searchOf(request, account, search.id)).brief.guidance.value).toContain(
        "Never mention hiring.",
    );

    // Autopilot approves the first person and drafts their intro; the Guard reads it before it
    // goes, finds "hiring" in it, and asks the recruiter instead.
    await page.goto(`/searches/${search.id}?view=plan`);
    await planCard(page, search.title).getByRole("button", { name: "Start search" }).click();
    await expectStatus(page, /^Running/);
    const [held] = await waitForDecisions(request, account, "message", 1, { search: search.id });
    expect(must(held).payload.guard).toContain("Never mention hiring.");
    expect(must(held).text).toContain("Never mention hiring.");
    await waitForCandidate(
        request,
        account,
        search.id,
        must(must(held).candidate_id),
        waitsOnRecruiter,
        30_000,
        "the held intro waiting for the recruiter",
    );
    expect(await sentTo(request, account, must(must(held).candidate_id))).toHaveLength(0);

    await sidebar(page)
        .getByRole("link", { name: /^Needs you/ })
        .click();
    await page
        .getByRole("tablist", { name: "Kinds" })
        .getByRole("tab", { name: /^Messages/ })
        .click();
    await expect(draftCard(page, must(held).person_name)).toContainText(
        "Parley held this back for you to read.",
    );
    const activity = await activityOf(request, account, must(must(held).candidate_id));
    expect(activity.some((a) => a.text.startsWith("Held the intro to"))).toBe(true);
});
