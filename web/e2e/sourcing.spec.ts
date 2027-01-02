import {
    expect,
    test,
    act,
    eventually,
    expectStatus,
    holds,
    openAs,
    sidebar,
    openDecisions,
    parleyTurns,
    peopleIn,
    personCard,
    planCard,
    proposalCards,
    readyRecruiter,
    replied,
    searchOf,
    send,
    startSearch,
    thread,
    turnOnPeopleSearch,
    waitForDecisions,
} from "./helpers";
import { must } from "../src/test/helpers";

/* What a sourcing round says when it can't do its job: a search that has spent its provider
   credits gets a suggestion to raise the allowance, and once it's raised the next round
   proposes people. A plan People Data Labs matches no one to says so, and widening it finds
   people. People Data Labs failing (down, or refusing Parley's own key) is Parley's to fix, so
   it's logged, not shown to the recruiter, costs no credits, and the next round tries again;
   when Parley's PDL account is out of credits for the month the round also says why it found
   no one. A rate limit is waited out and asked again in the same round. */

test("a search out of provider credits stops and suggests raising them; Accept raises them", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { credits: 0 });
    await startSearch(request, account, search.id);
    const [proposal] = await eventually(
        () => openDecisions(request, account, { kind: "proposal", search: search.id }),
        (open) => open.length > 0,
        45_000,
        "the credits suggestion",
    );
    expect(must(proposal).text).toContain("provider credits");
    expect(
        await openDecisions(request, account, { kind: "person", search: search.id }),
    ).toHaveLength(0);

    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: search.title }).click();
    const card = proposalCards(page).last();
    await expect(card).toContainText("has used its 0 provider credits");
    await card.getByRole("button", { name: "Accept" }).click();
    await expect
        .poll(async () => (await searchOf(request, account, search.id)).rules.credits)
        .toBe(100);

    // With credits again, the next round runs and proposes people, and doesn't ask about credits.
    const proposed = await waitForDecisions(
        request,
        account,
        "person",
        1,
        { search: search.id },
        120_000,
    );
    expect(proposed.length).toBeGreaterThan(0);
    expect(
        (await openDecisions(request, account, { kind: "proposal", search: search.id })).filter(
            (d) => d.text.includes("provider credits"),
        ),
    ).toHaveLength(0);
    await sidebar(page)
        .getByRole("link", { name: /^Needs you/ })
        .click();
    await page
        .getByRole("tablist", { name: "Kinds" })
        .getByRole("tab", { name: /^People/ })
        .click();
    await expect(personCard(page, must(proposed[0]).person_name)).toBeVisible();
});

test("a search that finds no one says so; widening the location and Find more finds people", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { line: 50 });
    const { brief } = await searchOf(request, account, search.id);
    // A role in Halifax only: one open to remote people would search every city.
    await act(request, account, "edit_section", `plan:search:${search.id}`, {
        section: "role",
        value: { ...brief.role.value, location: "Halifax, NS" },
    });
    await act(request, account, "edit_section", `plan:search:${search.id}`, {
        section: "criteria",
        value: { ...brief.criteria.value, locations: ["Halifax"] },
    });
    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: search.title }).click();
    const plan = planCard(page, search.title);
    await plan.getByRole("button", { name: "Start search" }).click();
    await expectStatus(page, /^Running/);
    const update = parleyTurns(page, "update").filter({
        hasText: "People Data Labs found no one who matches this plan.",
    });
    await expect(update).toHaveCount(1, { timeout: 30_000 });
    expect(await peopleIn(request, account, search.id)).toHaveLength(0);

    const who = plan.getByRole("region", { name: "Who to look for", exact: true });
    await who.getByRole("button", { name: "Edit who to look for" }).click();
    await who.getByLabel("Locations", { exact: true }).fill("Halifax\nToronto");
    await who.getByRole("button", { name: "Save" }).click();
    await expect(who).toContainText("Toronto");
    // Nobody is approved yet, so the chip for this isn't offered: it's typed.
    await send(page, "Find more people like the ones I approved");
    await replied(page);
    const [first] = await waitForDecisions(
        request,
        account,
        "person",
        1,
        { search: search.id },
        60_000,
    );
    await expect(
        parleyTurns(page, "update").filter({ hasText: /above your line and waiting for you/ }),
    ).toBeVisible({ timeout: 20_000 });
    await expect(
        thread(page)
            .getByRole("button", { name: must(first).person_name, exact: true })
            .first(),
    ).toBeVisible();
    // The note about the narrower plan stays as it was; it isn't repeated.
    await expect(update).toHaveCount(1);
});

test("a rate limit from People Data Labs is waited out and the same round finds people", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { line: 50 });
    await turnOnPeopleSearch(request, account, "rate-limited");
    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: search.title }).click();
    await planCard(page, search.title).getByRole("button", { name: "Start search" }).click();
    await expectStatus(page, /^Running/);
    const [first] = await waitForDecisions(
        request,
        account,
        "person",
        1,
        { search: search.id },
        60_000,
    );
    await expect(
        parleyTurns(page, "update").filter({ hasText: /above your line and waiting for you/ }),
    ).toBeVisible({ timeout: 20_000 });
    await expect(
        thread(page)
            .getByRole("button", { name: must(first).person_name, exact: true })
            .first(),
    ).toBeVisible();
    await expect(parleyTurns(page, "update").filter({ hasText: "People Data Labs" })).toHaveCount(
        0,
    );
});

for (const mode of ["unreachable", "refused", "out-of-credits"] as const) {
    test(`a round while People Data Labs is ${mode} adds no one and spends nothing; Find more once it's back brings people onto a card`, async ({
        page,
        request,
    }) => {
        test.slow();
        // Four credits and no outreach reserve at that size: a round that charged for the failed
        // search would leave the next one nothing to look with.
        const { account, search } = await readyRecruiter(request, { credits: 4, line: 50 });
        await turnOnPeopleSearch(request, account, mode);
        await openAs(page, account);
        await sidebar(page).getByRole("link", { name: search.title }).click();
        await planCard(page, search.title).getByRole("button", { name: "Start search" }).click();
        await expectStatus(page, /^Running/);
        // Rounds come every few seconds under the e2e clock, so this spans more than one.
        await holds(
            () => peopleIn(request, account, search.id),
            (rows) => rows.length === 0,
            Date.now() + 12_000,
            "an empty search while People Data Labs fails",
        );
        expect(
            await openDecisions(request, account, { kind: "proposal", search: search.id }),
        ).toHaveLength(0);
        // Parley's own account out of credits is why no one was found, so the recruiter hears
        // it once; an outage or a refused key isn't theirs to know about.
        const outOfCredits = parleyTurns(page, "update").filter({
            hasText: "People Data Labs has no credits left on Parley's account this month",
        });
        await expect(outOfCredits).toHaveCount(mode === "out-of-credits" ? 1 : 0);

        await turnOnPeopleSearch(request, account, "on");
        await send(page, "Find more people like the ones I approved");
        await replied(page);
        await expect(parleyTurns(page).last()).toContainText(
            "I've asked the search to look for more people",
        );
        const [first] = await waitForDecisions(
            request,
            account,
            "person",
            1,
            { search: search.id },
            60_000,
        );
        const update = parleyTurns(page, "update")
            .filter({ hasText: /above your line and waiting for you/ })
            .first();
        await expect(update).toBeVisible({ timeout: 20_000 });
        await expect(
            thread(page)
                .getByRole("button", { name: must(first).person_name, exact: true })
                .first(),
        ).toBeVisible();
    });
}
