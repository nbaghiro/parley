import { expect, test } from "@playwright/test";

import {
    INTRO_AND_FOLLOW_UP,
    holds,
    killWorker,
    messagesOf,
    openAs,
    personSheet,
    readyRecruiter,
    resolve,
    sentTo,
    sourced,
    waitForCandidate,
    waitForDecisions,
    waitForSent,
} from "../helpers";
import { must } from "../../src/test/must";

/* The Temporal worker dies, as a crash or a redeploy would, while an approved intro waits out its
   grace period. scripts/e2e.sh starts it again, and the CandidateWorkflow carries on from its
   history: the intro goes once, and the follow-up still goes on its day. This project runs after
   the others (playwright.config.ts), since every spec shares the one worker. */

test("the worker killed during an intro's grace period: the intro goes once and the follow-up still goes", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { sequence: INTRO_AND_FOLLOW_UP });
    const [person] = await sourced(request, account, search.id);
    const candidate = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    const [intro] = await waitForDecisions(request, account, "message", 1, { candidate });
    await resolve(request, account, must(intro).id, "approve");
    await killWorker();

    const [sent] = await waitForSent(request, account, candidate, 1, 60_000);
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        (r) => r.stage === "contacted" && /^Follow-up to \S+ sends/.test(r.next_step_line),
        30_000,
        "the follow-up scheduled",
    );
    // Day 3, the follow-up's, is 18 seconds after the intro under TIME_SCALE: until just before
    // it, Gmail has the intro alone.
    await holds(
        () => sentTo(request, account, candidate),
        (rows) => rows.length === 1,
        Date.parse(must(sent).sent_at) + 15_000,
        "one intro at Gmail",
    );
    expect(
        (await messagesOf(request, account, candidate)).filter((m) => m.status === "sent"),
    ).toHaveLength(1);

    await openAs(page, account, `/people?candidate=${candidate}`);
    await expect(personSheet(page).getByTestId("next-step")).toContainText(
        /^Follow-up to \S+ sends/,
    );

    await waitForSent(request, account, candidate, 2, 60_000);
    await holds(
        () => sentTo(request, account, candidate),
        (rows) => rows.length === 2,
        Date.now() + 6_000,
        "the intro and one follow-up",
    );
});
