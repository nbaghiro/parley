import {
    expect,
    test,
    INTRO_AND_FOLLOW_UP,
    activityOf,
    apiAs,
    ok,
    candidateRow,
    contactedCandidate,
    deliver,
    eventually,
    gmailSent,
    messagesOf,
    openAs,
    openDecisions,
    parleyTurns,
    personCard,
    personSheet,
    replyCard,
    sentTo,
    sidebar,
    turnsOf,
    waitForCandidate,
    waitForDecisions,
    waitForSent,
    finished,
    firstName,
    holds,
} from "./helpers";
import { must } from "../src/test/helpers";

/* Replies, through the whole stack: the fake Gmail delivers the person's reply, the mailbox is
   read, the CandidateWorkflow has the Writer classify it (FakeLLM reads plain phrases) and acts
   under "Approve intros" with the default answers (not now, questions, opt-outs):

   - a question the brief answers is answered alone; any other question waits as a reply
     decision with the drafted answer;
   - "not now" is answered alone, with a check-in scheduled only while a step is left;
   - an opt-out puts the person on the never-contact list;
   - interest becomes a hand-off: a Needs you card, an update in the search's thread and an
     email to the recruiter;
   - a decline ends the sequence;
   - an out-of-office answer is dropped, so the follow-ups carry on;
   - after any reply, the follow-ups never go.

   Most specs have the dev route read the mailbox straight away; the first leaves it to the
   worker's mailbox poll, then reads the last week again to check a reply seen twice is
   recorded once. */

test("a question the brief answers, found by the mailbox poll, is answered alone once, and the follow-up never goes", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, name } = await contactedCandidate(request, {
        sequence: INTRO_AND_FOLLOW_UP,
    });
    const intro = must(
        (await messagesOf(request, account, candidateId)).find((m) => m.key === "step:0"),
    );
    // The reply only lands in the mailbox; the worker's MailboxWorkflow poll is what reads it.
    const delivered = await deliver(
        request,
        account,
        candidateId,
        "Thanks for writing. Where is the role based?",
        "reply",
        { sync: false },
    );
    expect(delivered.replies).toEqual([]);

    const [answer] = await waitForSent(request, account, candidateId, 2);
    expect(must(answer).text).toContain("role is based in");
    expect(must(answer).thread_id).toBe(delivered.thread_id);
    expect(
        (await openDecisions(request, account)).filter((d) => d.candidate_id === candidateId),
    ).toHaveLength(0);
    const row = await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        (r) => r.stage === "replied",
    );
    expect(row.stage).toBe("replied");

    // A catch-up read lists the last week again, the reply with it: it isn't recorded or answered twice.
    const caughtUp = await deliver(request, account, candidateId, "", "unrelated");
    expect(caughtUp.caught_up).toBe(true);
    expect(caughtUp.replies).toEqual([]);
    expect(
        (await messagesOf(request, account, candidateId)).filter((m) => m.direction === "in"),
    ).toHaveLength(1);

    // Day 3 is 18 seconds after the intro under TIME_SCALE; watch until well past it.
    const due = new Date(must(intro.sent_at)).getTime() + 18_000;
    await holds(
        () => sentTo(request, account, candidateId),
        (rows) => rows.length === 2,
        due + 10_000,
        "only the intro and the answer sent",
    );
    expect(
        (await messagesOf(request, account, candidateId)).find((m) => m.key === "step:1")?.status ??
            "none",
    ).not.toBe("sent");
    expect(
        (await messagesOf(request, account, candidateId)).filter((m) => m.direction === "in"),
    ).toHaveLength(1);
    expect(
        (await candidateRow(request, account, search.id, candidateId)).next_step?.kind ?? "none",
    ).not.toBe("send");

    // The sheet's timeline has the intro, the reply and the answer, and no follow-up to come.
    await openAs(page, account, `/people?candidate=${candidateId}`);
    const sheet = personSheet(page);
    await expect(sheet.getByRole("heading", { name, level: 2 })).toBeVisible();
    await expect(sheet.getByTestId("next-step")).not.toContainText(/Follow-up to \S+ sends/);
    const timeline = sheet.getByRole("list", { name: "Sent, received and scheduled" });
    await expect(timeline.getByRole("listitem")).toHaveCount(3);
    await timeline.getByRole("button", { name: /Replied/ }).click();
    await expect(timeline).toContainText("Where is the role based?");
    await timeline.getByRole("button", { name: /Sent/ }).last().click();
    await expect(timeline).toContainText("role is based in");
});

test("any other question waits as a reply decision; Send answer sends it", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, candidateId, name } = await contactedCandidate(request);
    await deliver(
        request,
        account,
        candidateId,
        "What does the on-call rotation look like on this team?",
    );
    await waitForDecisions(request, account, "reply", 1, { candidate: candidateId });
    expect(await sentTo(request, account, candidateId)).toHaveLength(1);

    await openAs(page, account, "/needs?tab=replies");
    const card = replyCard(page, name);
    await expect(card).toBeVisible();
    await expect(card).toContainText("on-call rotation");
    await expect(card.getByRole("group", { name: "Parley's answer" })).toContainText(
        "I'll find out the details",
    );
    await card.getByRole("button", { name: "Send answer" }).click();
    const [answer] = await waitForSent(request, account, candidateId, 2);
    expect(must(answer).text).toContain("I'll find out the details");
    await expect
        .poll(async () => (await openDecisions(request, account, { kind: "reply" })).length)
        .toBe(0);

    // Activity says each thing once: the intro went, they replied, the answer went.
    await sidebar(page).getByRole("link", { name: "Activity", exact: true }).click();
    const main = page.getByRole("main");
    await expect(main.getByRole("button", { name: `Sent the answer to ${name}` })).toBeVisible();
    for (const line of [`Sent the intro to ${name}`, `${name} replied`])
        await expect(main.getByRole("button", { name: line, exact: true })).toHaveCount(1);
    await expect(main).not.toContainText(`${name} was contacted`);
});

test("not now is answered alone and a check-in is scheduled while a step is left", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId } = await contactedCandidate(request, {
        sequence: INTRO_AND_FOLLOW_UP,
    });
    await deliver(
        request,
        account,
        candidateId,
        "Not right now, I'm in the middle of a launch. Maybe in a few months.",
    );

    const [answer] = await waitForSent(request, account, candidateId, 2);
    expect(must(answer).text).toContain("checked back in a few months");
    // It replies to their email, not to Parley's intro.
    expect(must(answer).in_reply_to).toMatch(/@mail\.example>$/);
    const row = await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        (r) => r.next_step?.kind === "check_in",
        30_000,
        "a check-in",
    );
    expect(row.next_step_line).not.toBe("");

    await openAs(page, account, `/people?candidate=${candidateId}`);
    const sheet = personSheet(page);
    const next = sheet.getByTestId("next-step");
    await expect(next).toContainText(row.next_step_line);
    await expect(next).toContainText(/^Checking in with /);

    // Send now brings the check-in forward, written as one, on the same thread.
    await sheet.getByRole("button", { name: "Send now" }).click();
    await expect(sheet.getByRole("status")).toHaveText("Sending now.");
    const [checkIn, earlier] = await waitForSent(request, account, candidateId, 3);
    expect(must(checkIn).thread_id).toBe(must(earlier).thread_id);
    expect(must(checkIn).text).not.toContain("follow up on my note");
    expect(must(checkIn).text).toContain("checking in");
    await page.reload();
    await expect(personSheet(page).getByTestId("next-step")).not.toContainText("Checking in");
});

test("not now after the last step is answered alone and nothing is promised later", async ({
    request,
}) => {
    test.slow();
    const { account, search, candidateId } = await contactedCandidate(request);
    await deliver(
        request,
        account,
        candidateId,
        "Not right now, I'm in the middle of a launch. Maybe in a few months.",
    );

    await waitForSent(request, account, candidateId, 2);
    const row = await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        finished,
        30_000,
        "the sequence finished",
    );
    expect(row.next_step?.kind ?? "none").not.toBe("check_in");
    expect(await sentTo(request, account, candidateId)).toHaveLength(2);
});

test("an opt-out puts the person on the never-contact list, confirms it once, and nothing more goes to them", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, personId, name } = await contactedCandidate(request);
    await deliver(request, account, candidateId, "Please stop emailing me.");

    await eventually(
        () => ok(apiAs(request, account).GET("/api/never-contact")),
        (list) => list.some((n) => n.person_id === personId),
        30_000,
        "the opt-out recorded",
    );
    const list = await ok(apiAs(request, account).GET("/api/never-contact"));
    expect(list.find((n) => n.person_id === personId)?.reason).toBe("opted_out");
    expect((await candidateRow(request, account, search.id, candidateId)).do_not_contact).toBe(
        "opted_out",
    );
    // The rules answer opt-outs alone, so one short confirmation goes, and nothing after it.
    const [confirmation] = await waitForSent(request, account, candidateId, 2, 30_000);
    expect(must(confirmation).text).toContain("won't contact you again");
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        finished,
        30_000,
        "the sequence stopped",
    );
    expect(await sentTo(request, account, candidateId)).toHaveLength(2);

    await openAs(page, account, "/rules");
    const never = page.getByRole("region", { name: "Never contact" });
    await expect(never).toContainText(name);
    await openAs(page, account, `/people?candidate=${candidateId}`);
    await expect(personSheet(page).getByTestId("next-step")).toContainText(
        "Unsubscribed. Parley won't contact them again.",
    );

    // One line for the reply and one for the decline that says why. Reading the reply and the
    // never-contact entry made with the decline would only repeat them.
    await openAs(page, account, "/activity");
    const main = page.getByRole("main");
    const lines = main.getByRole("listitem");
    await expect(lines.filter({ hasText: `${name} declined` })).toHaveCount(1);
    await expect(lines.filter({ hasText: `${name} declined` })).toContainText(
        "Asked not to be contacted",
    );
    await expect(lines.filter({ hasText: `${name} replied` })).toHaveCount(1);
    await expect(main).not.toContainText(`Read ${name}'s reply`);
    await expect(main).not.toContainText(`${name} asked not to be contacted again`);
    await expect(main).not.toContainText("opted_out");
});

test("interest becomes a hand-off: Needs you, an update in the thread, an email to the recruiter, then Mark handled", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, name } = await contactedCandidate(request);
    await deliver(
        request,
        account,
        candidateId,
        "Sounds good, I'd be happy to talk. I'm interested.",
    );

    const [handoff] = await waitForDecisions(request, account, "handoff", 1, {
        candidate: candidateId,
    });
    expect(must(handoff).text).toContain(name);
    await eventually(
        () => turnsOf(request, account, search.id),
        (turns) =>
            turns.some((t) => t.kind === "update" && t.cards.some((c) => c.type === "person")),
        20_000,
        "the hand-off posted",
    );
    await eventually(
        () => activityOf(request, account),
        (rows) => rows.some((r) => r.verb === "recruiter.emailed"),
        20_000,
        "the recruiter emailed",
    );
    // The note to the recruiter is in Gmail once, to their own address, about this person.
    const notes = (await gmailSent(request, account)).filter((e) => e.to === account.email);
    expect(notes).toHaveLength(1);
    expect(must(notes[0]).subject).toContain(name);
    expect(must(notes[0]).text).toContain("interested");

    // In the search's thread, as an update with the person's card.
    await openAs(page, account, `/searches/${search.id}`);
    const update = parleyTurns(page, "update").filter({ has: personCard(page, name) });
    await expect(update.first()).toBeVisible();

    // They write again before the recruiter has handled it: the replies go on the timeline,
    // and Parley neither answers nor hands them over a second time.
    const before = (await messagesOf(request, account, candidateId)).length;
    await deliver(request, account, candidateId, "One more thing: where is the role based?");
    await deliver(
        request,
        account,
        candidateId,
        "Also keen to hear about the team. I'm interested, let's talk.",
    );
    await eventually(
        () => messagesOf(request, account, candidateId),
        (rows) =>
            rows.length === before + 2 && rows.every((m) => m.direction === "out" || m.intent),
        30_000,
        "both replies read",
    );
    expect((await openDecisions(request, account, { kind: "handoff" })).length).toBe(1);
    expect((await openDecisions(request, account, { kind: "reply" })).length).toBe(0);
    expect(
        (await messagesOf(request, account, candidateId))
            .filter((m) => m.direction === "out")
            .map((m) => m.key),
    ).toEqual(["step:0"]);
    expect((await gmailSent(request, account)).filter((e) => e.to === account.email)).toHaveLength(
        1,
    );

    // On Needs you, first, under Handed to you: the note's link opens it.
    await page.goto(must(/https?:\/\/\S+\/needs\b/.exec(must(notes[0]).text))[0]);
    await page.getByRole("tab", { name: /^Handed to you/ }).click();
    const card = personCard(page, name);
    await expect(card).toContainText("Handed to you");
    await card.getByRole("button", { name: "Mark handled" }).click();
    await expect(card.getByRole("status")).toHaveText(`Marked handled. ${name} is off Needs you.`);
    await expect
        .poll(async () => (await candidateRow(request, account, search.id, candidateId)).stage)
        .toBe("handed_off");
    expect((await openDecisions(request, account, { kind: "handoff" })).length).toBe(0);
    await page.reload();
    await expect(page.getByRole("tab", { name: /^Handed to you/ })).toHaveCount(0);
    await expect(personCard(page, name)).toHaveCount(0);
});

test("a decline ends the sequence with nothing more sent, and the person sheet says Declined", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, name } = await contactedCandidate(request, {
        sequence: INTRO_AND_FOLLOW_UP,
    });
    await deliver(request, account, candidateId, "Not interested, thanks. I'm happy where I am.");
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        (r) => r.stage === "declined",
        30_000,
        "declined",
    );
    const inbound = (await messagesOf(request, account, candidateId)).filter(
        (m) => m.direction === "in",
    );
    expect(inbound[0]?.intent).toBe("decline");
    expect(
        (await openDecisions(request, account)).filter((d) => d.candidate_id === candidateId),
    ).toHaveLength(0);

    // What the recruiter sees: the reply on the sheet's timeline, the stage, and nothing planned.
    await openAs(page, account, `/people?candidate=${candidateId}`);
    const sheet = personSheet(page);
    await expect(sheet.getByRole("heading", { name, level: 2 })).toBeVisible();
    await expect(sheet).toContainText("Declined");
    const timeline = sheet.getByRole("list", { name: "Sent, received and scheduled" });
    await timeline.getByRole("button", { name: /Replied/ }).click();
    await expect(timeline).toContainText("happy where I am");
    await expect(sheet.getByRole("button", { name: "Send now" })).toHaveCount(0);

    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        finished,
        30_000,
        "the sequence stopped",
    );
    expect(await sentTo(request, account, candidateId)).toHaveLength(1);
    await page.goto("/people?stage=declined");
    await expect(page.getByRole("list", { name: "People" })).toContainText(name);
});

test("an out-of-office answer isn't a reply: the stage stays, nothing waits on the recruiter, and the follow-up still goes", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId } = await contactedCandidate(request, {
        sequence: INTRO_AND_FOLLOW_UP,
    });
    await deliver(
        request,
        account,
        candidateId,
        "I'm out of the office until Monday with limited access to email.",
        "auto_reply",
    );

    // The follow-up goes on its day as if nothing had arrived.
    const [followUp] = await waitForSent(request, account, candidateId, 2, 45_000);
    expect(must(followUp).text).not.toContain("out of the office");
    const row = await candidateRow(request, account, search.id, candidateId);
    expect(row.stage).toBe("contacted");
    expect(
        (await messagesOf(request, account, candidateId)).filter((m) => m.direction === "in"),
    ).toHaveLength(0);
    expect(
        (await openDecisions(request, account)).filter((d) => d.candidate_id === candidateId),
    ).toHaveLength(0);

    // The sheet shows the two emails and no reply.
    await openAs(page, account, `/people?candidate=${candidateId}`);
    const timeline = personSheet(page).getByRole("list", { name: "Sent, received and scheduled" });
    await expect(timeline.getByRole("button", { name: /Sent/ })).toHaveCount(2);
    await expect(timeline.getByRole("button", { name: /Replied/ })).toHaveCount(0);
    await page.goto("/needs?tab=replies");
    await expect(page.getByRole("main")).not.toContainText("out of the office");
});

test("a reply Parley couldn't read waits with no answer; Open timeline, Keep Parley on it and Cancel change nothing, and the answer written is what goes", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, name } = await contactedCandidate(request);
    // FakeLLM fails to read a reply with this phrase, so Parley asks with no answer drafted.
    await deliver(request, account, candidateId, "Could we talk about the team? simulate an error");
    await waitForDecisions(request, account, "reply", 1, { candidate: candidateId });

    await openAs(page, account, "/needs?tab=replies");
    const card = replyCard(page, name);
    await expect(card).toContainText("Could we talk about the team?");
    await expect(card.getByRole("group", { name: "Parley's answer" })).toHaveCount(0);

    await card.getByRole("button", { name: "Open timeline" }).click();
    const sheet = personSheet(page);
    await expect(sheet.getByRole("heading", { name, level: 2 })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(sheet).toHaveCount(0);

    await card.getByRole("button", { name: "Take over", exact: true }).click();
    await expect(card).toContainText("Take over from Parley?");
    await card.getByRole("button", { name: "Keep Parley on it" }).click();
    await expect(card).not.toContainText("Take over from Parley?");

    await card.getByRole("button", { name: "Write answer" }).click();
    const form = card.getByRole("form", { name: "Edit answer" });
    await form.getByLabel("Answer").fill("Not this one.");
    await card.getByRole("button", { name: "Cancel" }).click();
    await expect(form).toHaveCount(0);
    await expect(card.getByRole("button", { name: "Write answer" })).toBeVisible();
    expect((await candidateRow(request, account, search.id, candidateId)).stage).toBe("replied");
    expect(await openDecisions(request, account, { kind: "reply" })).toHaveLength(1);

    await card.getByRole("button", { name: "Write answer" }).click();
    await form
        .getByLabel("Answer")
        .fill("Of course. The team is six engineers in Toronto. Does Thursday work for a call?");
    await card.getByRole("button", { name: "Save" }).click();
    await expect(card.getByRole("status")).toHaveText("Your changes are saved.");
    await expect(card.getByTestId("reply-answer")).toContainText("six engineers in Toronto");
    await card.getByRole("button", { name: "Send answer" }).click();
    const [answer] = await waitForSent(request, account, candidateId, 2);
    expect(must(answer).text).toContain("six engineers in Toronto");
});

test("Not now on a not-now reply plans no check-in, as the card says", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, name } = await contactedCandidate(request, {
        sequence: INTRO_AND_FOLLOW_UP,
        answers: ["question", "opt_out"],
    });
    await deliver(
        request,
        account,
        candidateId,
        "Not right now, maybe check back in a few months.",
    );
    await waitForDecisions(request, account, "reply", 1, { candidate: candidateId });

    await openAs(page, account, "/needs?tab=replies");
    const card = replyCard(page, name);
    await card.getByRole("button", { name: "Not now" }).click();
    await expect(card.getByTestId("reply-status")).toHaveText(
        `Marked not now. Parley won't follow up with ${firstName(name)}.`,
    );
    const row = await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        finished,
        30_000,
        "the sequence finished",
    );
    expect(row.next_step?.kind).not.toBe("check_in");
    await openAs(page, account, `/people?candidate=${candidateId}`);
    await expect(personSheet(page).getByTestId("next-step")).not.toContainText("Checking in");
    expect(await sentTo(request, account, candidateId)).toHaveLength(1);
});

test("Not now closes a reply without an answer, and nothing more goes to them", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, candidateId, name } = await contactedCandidate(request);
    await deliver(request, account, candidateId, "What does on-call look like for this team?");
    await waitForDecisions(request, account, "reply", 1, { candidate: candidateId });

    await openAs(page, account, "/needs?tab=replies");
    const card = replyCard(page, name);
    await expect(card.getByRole("group", { name: "Parley's answer" })).toBeVisible();
    await card.getByRole("button", { name: "Not now" }).click();
    await expect(card.getByTestId("reply-status")).toHaveText(
        `Marked not now. Parley won't follow up with ${firstName(name)}.`,
    );
    await expect(card.getByText("Marked not now.", { exact: false })).toHaveCount(1);
    await expect
        .poll(async () => (await openDecisions(request, account, { kind: "reply" })).length)
        .toBe(0);
    const answers = (await messagesOf(request, account, candidateId)).filter(
        (m) => m.direction === "out" && m.key !== "step:0",
    );
    expect(answers.map((m) => m.status)).toEqual(["cancelled"]);
    await holds(
        () => sentTo(request, account, candidateId),
        (rows) => rows.length === 1,
        Date.now() + 6_000,
        "only the intro sent",
    );
    await page.reload();
    await expect(replyCard(page, name)).toHaveCount(0);
});
