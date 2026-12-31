import {
    expect,
    test,
    eventually,
    openAs,
    sidebar,
    openDecisions,
    personCard,
    proposalCards,
    readyRecruiter,
    searchOf,
    startSearch,
    waitForDecisions,
} from "./helpers";
import { must } from "../src/test/must";

/* What a sourcing round says when it can't do its job: a search that has spent its provider
   credits gets a suggestion to raise the allowance, and once it's raised the next round
   proposes people. (People Data Labs refusing Parley's own key is Parley's to fix, so it's
   logged, not shown to the recruiter.) */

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
