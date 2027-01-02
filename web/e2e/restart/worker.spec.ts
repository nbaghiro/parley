import {
    expect,
    test,
    INTRO_AND_FOLLOW_UP,
    contactedCandidate,
    deliver,
    draftCard,
    killWorker,
    messagesOf,
    openAs,
    personCard,
    personSheet,
    readyRecruiter,
    resolve,
    sentTo,
    sourced,
    startWorker,
    stopWorker,
    temporalReachable,
    waitForCandidate,
    waitForDecisions,
    waitForSent,
    waitsOnRecruiter,
} from "../helpers";
import { must } from "../../src/test/helpers";

/* The Temporal worker goes away, as a crash, a redeploy or an outage would, and comes back.
   scripts/e2e.sh starts it again at once after killWorker, and only once startWorker ends the
   outage after stopWorker. As it starts, the worker reconciles (api/app/reconcile.py): it starts
   any workflow that should be running and isn't. Workflows carry on from their history, so what
   the recruiter did in the meantime happens once.

   This project runs after the others (playwright.config.ts), since every spec shares the one
   worker, and these run one at a time so one outage never overlaps another. */

test.describe.configure({ mode: "default" });

test.afterEach(async () => {
    await startWorker();
});

/** The person's sequence has moved past its last send: nothing more goes unless they reply. */
const doneSending = (line: string) => /Waiting for \S+ reply|Nothing is planned/.test(line);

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

    await waitForSent(request, account, candidate, 1, 60_000);
    // Once the follow-up is scheduled, the workflow is past the intro's send.
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        (r) => r.stage === "contacted" && /^Follow-up to \S+ sends/.test(r.next_step_line),
        30_000,
        "the follow-up scheduled",
    );
    expect(await sentTo(request, account, candidate)).toHaveLength(1);
    expect(
        (await messagesOf(request, account, candidate)).filter((m) => m.status === "sent"),
    ).toHaveLength(1);

    await openAs(page, account, `/people?candidate=${candidate}`);
    await expect(personSheet(page).getByTestId("next-step")).toContainText(
        /^Follow-up to \S+ sends/,
    );

    await waitForSent(request, account, candidate, 2, 60_000);
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        (r) => doneSending(r.next_step_line),
        30_000,
        "the sequence finished",
    );
    expect(await sentTo(request, account, candidate)).toHaveLength(2);
});

test("an intro approved while the worker is down goes once it's back, once, and shows as sent", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request);
    const [person] = await sourced(request, account, search.id);
    const name = must(person).person_name;
    const candidate = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    await waitForDecisions(request, account, "message", 1, { candidate });
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        waitsOnRecruiter,
        30_000,
        "the intro waiting for approval",
    );
    await stopWorker();

    await openAs(page, account, "/needs?tab=drafts");
    const card = draftCard(page, name);
    await card.getByRole("button", { name: "Approve and send" }).click();
    await expect(card.getByTestId("draft-status")).toHaveText(/^Approved\./);
    expect(await sentTo(request, account, candidate)).toHaveLength(0);

    await startWorker();
    await waitForSent(request, account, candidate, 1, 60_000);
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        (r) => r.stage === "contacted" && doneSending(r.next_step_line),
        30_000,
        "the intro recorded as sent",
    );
    expect(await sentTo(request, account, candidate)).toHaveLength(1);

    await openAs(page, account, `/people?candidate=${candidate}`);
    const timeline = personSheet(page).getByRole("list", { name: "Sent, received and scheduled" });
    await expect(timeline.getByRole("listitem")).toHaveCount(1);
    await expect(timeline.getByRole("button", { name: /Sent/ })).toBeVisible();
});

test("a reply that arrives while the worker is down is read and answered once it's back", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, name } = await contactedCandidate(request);
    await stopWorker();
    // The reply only lands in the mailbox; the worker's mailbox poll is what reads it.
    const delivered = await deliver(
        request,
        account,
        candidateId,
        "Thanks for writing. Where is the role based?",
        "reply",
        { sync: false },
    );
    expect(delivered.replies).toEqual([]);

    await startWorker();
    const [answer] = await waitForSent(request, account, candidateId, 2, 60_000);
    expect(must(answer).text).toContain("role is based in");
    expect(must(answer).thread_id).toBe(delivered.thread_id);
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        (r) => r.stage === "replied",
        30_000,
        "the reply read",
    );
    expect(
        (await messagesOf(request, account, candidateId)).filter((m) => m.direction === "in"),
    ).toHaveLength(1);

    await openAs(page, account, `/people?candidate=${candidateId}`);
    const sheet = personSheet(page);
    await expect(sheet.getByRole("heading", { name, level: 2 })).toBeVisible();
    const timeline = sheet.getByRole("list", { name: "Sent, received and scheduled" });
    await expect(timeline.getByRole("listitem")).toHaveCount(3);
    await timeline.getByRole("button", { name: /Replied/ }).click();
    await expect(timeline).toContainText("Where is the role based?");
    await timeline.getByRole("button", { name: /Sent/ }).last().click();
    await expect(timeline).toContainText("role is based in");
});

test("someone approved while Temporal and the worker are down gets their intro once the worker is back", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request);
    const [person] = await sourced(request, account, search.id);
    const name = must(person).person_name;
    const candidate = must(must(person).candidate_id);
    await stopWorker();
    await temporalReachable(request, account, false);

    // The approval is saved, and the start of their workflow is dropped.
    await openAs(page, account, "/needs?tab=people");
    await personCard(page, name).getByRole("button", { name: "Approve", exact: true }).click();
    await expect(personCard(page, name).getByRole("status")).toHaveText(`Approved ${name}.`);
    expect(await temporalReachable(request, account, true)).toContain("CandidateWorkflow");

    // The worker's reconcile finds them approved with no workflow and starts it: the Writer
    // drafts the intro.
    await startWorker();
    await waitForDecisions(request, account, "message", 1, { candidate }, 60_000);
    await page.goto("/needs?tab=drafts");
    const card = draftCard(page, name);
    await expect(card).toContainText(`Intro email to ${name}`);
    await card.getByRole("button", { name: "Approve and send" }).click();

    await waitForSent(request, account, candidate, 1, 60_000);
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        (r) => r.stage === "contacted" && doneSending(r.next_step_line),
        30_000,
        "the intro recorded as sent",
    );
    expect(await sentTo(request, account, candidate)).toHaveLength(1);
});
