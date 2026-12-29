import { expect, test } from "@playwright/test";

import {
    activityOf,
    draftCard,
    messagesOf,
    openAs,
    openDecisions,
    personCard,
    personSheet,
    readyRecruiter,
    resolvedDecisions,
    sentTo,
    sourced,
    waitForCandidate,
    waitForDecisions,
    waitForSent,
    holds,
} from "./helpers";
import { must } from "../src/test/must";

/* The same decision answered twice at once, as a recruiter with Needs you open in two tabs
   does: both tabs press Approve together. Parley acts once: one CandidateWorkflow and one intro
   draft for the person, one email at Gmail for the intro, and one resolved decision each time. */

test("two tabs approve the same person, then the same intro, at once: one draft, one email, one decision each", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros" });
    const [person] = await sourced(request, account, search.id);
    const name = must(person).person_name;
    const candidate = must(must(person).candidate_id);

    const other = await page.context().newPage();
    await openAs(page, account, "/needs?tab=people");
    await openAs(other, account, "/needs?tab=people");
    const cards = [personCard(page, name), personCard(other, name)];
    for (const card of cards)
        await expect(card.getByRole("button", { name: "Approve", exact: true })).toBeVisible();
    await Promise.all(
        cards.map((card) => card.getByRole("button", { name: "Approve", exact: true }).click()),
    );
    for (const card of cards) await expect(card.getByRole("status")).toBeVisible();

    const [intro] = await waitForDecisions(request, account, "message", 1, { candidate });
    const approvedPeople = (await resolvedDecisions(request, account, "person")).filter(
        (d) => d.candidate_id === candidate,
    );
    expect(approvedPeople).toHaveLength(1);
    expect
        .soft(
            (await activityOf(request, account, candidate)).filter(
                (a) => a.verb === "candidate.approved",
            ),
            "one approval in Activity",
        )
        .toHaveLength(1);
    // One workflow drafting: a single intro and a single question about it, however long it waits.
    await holds(
        async () => ({
            messages: await messagesOf(request, account, candidate),
            open: (await openDecisions(request, account, { kind: "message" })).filter(
                (d) => d.candidate_id === candidate,
            ),
        }),
        ({ messages, open }) => messages.length === 1 && open.length === 1,
        Date.now() + 3_000,
        "one intro draft and one decision",
    );

    await openAs(page, account, "/needs?tab=drafts");
    await openAs(other, account, "/needs?tab=drafts");
    const drafts = [draftCard(page, name), draftCard(other, name)];
    for (const card of drafts)
        await expect(card.getByRole("button", { name: "Approve and send" })).toBeVisible();
    await Promise.all(
        drafts.map((card) => card.getByRole("button", { name: "Approve and send" }).click()),
    );

    await waitForSent(request, account, candidate);
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        (r) => r.stage === "contacted",
        30_000,
        "stage contacted",
    );
    // Past another grace period, still one email at Gmail and one sent row.
    await holds(
        () => sentTo(request, account, candidate),
        (rows) => rows.length === 1,
        Date.now() + 8_000,
        "one email at Gmail",
    );
    const [email] = await sentTo(request, account, candidate);
    expect(must(email).message_id).toBe(must(intro).message_id);
    const sent = (await messagesOf(request, account, candidate)).filter(
        (m) => m.direction === "out" && m.status === "sent",
    );
    expect(sent).toHaveLength(1);
    expect(
        (await resolvedDecisions(request, account, "message")).filter(
            (d) => d.candidate_id === candidate,
        ),
    ).toHaveLength(1);
    expect(
        (await openDecisions(request, account)).filter((d) => d.candidate_id === candidate),
    ).toHaveLength(0);
    const activity = await activityOf(request, account, candidate);
    expect(activity.filter((a) => a.verb === "message.approved")).toHaveLength(1);
    expect(activity.filter((a) => a.verb === "message.sent")).toHaveLength(1);

    // After a reload both tabs agree: nothing left to answer, and the person's intro is sent.
    for (const tab of [page, other]) {
        await openAs(tab, account, `/people?candidate=${candidate}`);
        await expect(personSheet(tab).getByTestId("next-step")).toContainText(
            /Waiting for \S+ reply|Nothing is planned/,
        );
    }
    await other.close();
});
