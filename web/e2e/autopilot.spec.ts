import { expect, test } from "@playwright/test";

import {
    deliver,
    planCard,
    openAs,
    openDecisions,
    peopleIn,
    outboxOf,
    readyRecruiter,
    reviewItems,
    personCard,
    searchOf,
    setSearchAutonomy,
    eventually,
    waitForCandidate,
    waitForDecisions,
    expectStatus,
} from "./helpers";
import { must } from "../src/test/must";

/* A search on Autopilot, end to end with nothing to approve until someone is interested: the
   recruiter switches the search to Autopilot from its header and starts it; the SearchWorkflow
   approves everyone at or above the line itself, each CandidateWorkflow drafts and sends the
   intro on its own, and the only decision that ever reaches Needs you is the hand-off. */

test("Autopilot sources, approves and writes on its own, and asks only about the hand-off", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros", target: 2 });

    await openAs(page, account, `/searches/${search.id}?view=plan`);
    await setSearchAutonomy(page, "autopilot");
    await expect
        .poll(async () => (await searchOf(request, account, search.id)).rules.autonomy)
        .toBe("autopilot");
    await planCard(page, search.title).getByRole("button", { name: "Start search" }).click();
    await expectStatus(page, /^Running/);

    // Everyone above the line is approved and written to, with nothing asked.
    const sent = await eventually(
        () => outboxOf(request, account),
        (rows) => rows.length >= 2,
        45_000,
        "intros sent on Autopilot",
    );
    expect(await openDecisions(request, account)).toHaveLength(0);
    const contacted = (await peopleIn(request, account, search.id)).filter(
        (r) => r.stage === "contacted",
    );
    expect(contacted.length).toBeGreaterThanOrEqual(2);
    await expectStatus(page, /in outreach/, { timeout: 15_000 });

    // Interest is the one thing that reaches the recruiter.
    const target =
        contacted.find((r) => r.candidate_id === must(sent[0]).candidate_id) ?? must(contacted[0]);
    await deliver(
        request,
        account,
        target.candidate_id,
        "Sounds good, I'm interested. Let's talk.",
    );
    await waitForDecisions(request, account, "handoff", 1, { candidate: target.candidate_id });
    await waitForCandidate(
        request,
        account,
        search.id,
        target.candidate_id,
        (r) => r.stage === "interested",
    );
    const open = await openDecisions(request, account);
    expect(open.map((d) => d.kind)).toEqual(["handoff"]);

    await page.goto("/needs");
    await expect(reviewItems(page)).toHaveCount(1);
    await expect(personCard(page, target.name)).toContainText("Handed to you");
});
