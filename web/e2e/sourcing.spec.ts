import {
    expect,
    test,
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
    startSearch,
    thread,
    turnOnPeopleSearch,
    waitForDecisions,
} from "./helpers";
import { must } from "../src/test/must";

/* What a sourcing round says when it can't do its job: a search that has spent its provider
   credits gets a suggestion to raise the allowance, and once it's raised the next round
   proposes people. People Data Labs failing (down, or refusing Parley's own key) is Parley's to
   fix, so it's logged, not shown to the recruiter, costs no credits, and the next round tries
   again. */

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

for (const mode of ["unreachable", "refused"] as const) {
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

        await turnOnPeopleSearch(request, account, "on");
        await page
            .getByRole("button", { name: "Find more people like the ones I approved" })
            .click();
        await page.getByLabel("Message Parley").press("Enter");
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
