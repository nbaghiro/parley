import { expect, test } from "@playwright/test";

import {
    candidateRow,
    contactedCandidate,
    deliver,
    draftCard,
    firstName,
    openAs,
    personSheet,
    readyRecruiter,
    replyCard,
    resolve,
    sentTo,
    sourced,
    waitForCandidate,
    waitForDecisions,
} from "./helpers";
import { must } from "../src/test/must";

/* Handing a person over: the recruiter takes over from the person sheet or from a reply card,
   and Parley stops writing to them. LinkedIn steps are always the recruiter's to send: the draft
   waits, "I sent it" records it, and a reply they got on LinkedIn is added from the sheet and
   read like any other. */

test("Take over on the person sheet hands them to the recruiter and stops Parley", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId } = await contactedCandidate(request);

    await openAs(page, account, `/people?candidate=${candidateId}`);
    const sheet = personSheet(page);
    await sheet.getByRole("button", { name: "Take over", exact: true }).click();
    await expect
        .poll(async () => (await candidateRow(request, account, search.id, candidateId)).stage)
        .toBe("handed_off");
    await expect(sheet.getByRole("button", { name: "Take over", exact: true })).toHaveCount(0);
    expect(await sentTo(request, account, candidateId)).toHaveLength(1);
});

test("Take over on a reply card hands the conversation over and sends no answer", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, name } = await contactedCandidate(request);
    await deliver(request, account, candidateId, "What does on-call look like for this team?");
    await waitForDecisions(request, account, "reply", 1, { candidate: candidateId });

    await openAs(page, account, "/needs?tab=replies");
    const card = replyCard(page, name);
    await card.getByRole("button", { name: "Take over", exact: true }).click();
    await expect(card).toContainText("Take over from Parley?");
    await card.getByRole("button", { name: "Take over", exact: true }).last().click();
    await expect(card.getByRole("status")).toHaveText(`${firstName(name)} is handed to you.`);
    await expect
        .poll(async () => (await candidateRow(request, account, search.id, candidateId)).stage)
        .toBe("handed_off");
    expect(await sentTo(request, account, candidateId)).toHaveLength(1);
});

test("a LinkedIn step waits for the recruiter, I sent it records it, and a LinkedIn reply is read", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, {
        autonomy: "intros",
        sequence: [{ day: 0, channel: "linkedin", label: "Connection note" }],
    });
    const [person] = await sourced(request, account, search.id);
    const candidateId = must(must(person).candidate_id);
    const name = must(person).person_name;
    await resolve(request, account, must(person).id, "approve");
    await waitForDecisions(request, account, "message", 1, { candidate: candidateId });

    // LinkedIn always waits for the recruiter: Parley never sends there.
    await openAs(page, account, "/needs?tab=drafts");
    const card = draftCard(page, name);
    await expect(card).toContainText("You send this one on LinkedIn.");
    await card.getByRole("button", { name: "I sent it" }).click();
    await expect(card.getByRole("status")).toHaveText(`Marked sent. ${name} is now contacted.`);
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        (r) => r.stage === "contacted",
        20_000,
        "contacted",
    );
    expect(await sentTo(request, account, candidateId)).toHaveLength(0);

    // Their answer came on LinkedIn: the recruiter adds it, and Parley reads it.
    await page.goto(`/people?candidate=${candidateId}`);
    const sheet = personSheet(page);
    await sheet.getByRole("button", { name: "Add a reply from LinkedIn" }).click();
    await sheet
        .getByLabel(`What ${firstName(name)} wrote on LinkedIn`)
        .fill("Thanks, but I'm not interested.");
    await sheet.getByRole("button", { name: "Add reply" }).click();
    await expect(sheet.getByRole("status")).toContainText("Parley is reading the reply");
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        (r) => r.stage === "declined",
        30_000,
        "declined",
    );
});
