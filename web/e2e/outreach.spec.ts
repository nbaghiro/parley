import {
    expect,
    test,
    INTRO_AND_FOLLOW_UP,
    candidateRow,
    contactedCandidate,
    draftCard,
    messagesOf,
    openAs,
    openDecisions,
    personSheet,
    planCard,
    readyRecruiter,
    resolve,
    sentTo,
    sourced,
    waitForCandidate,
    waitForDecisions,
    waitForSent,
    finished,
    waitsOnRecruiter,
    firstName,
    holds,
} from "./helpers";
import { must } from "../src/test/helpers";

/* A person's sequence in their CandidateWorkflow, under "Approve intros": the Writer drafts the
   intro and asks a message decision; the recruiter edits and approves it; the send waits a grace
   period (four seconds in e2e) in which Cancel puts it back; then it goes through the fake Gmail.
   The follow-up drafts and sends on its own on day 3 (18 seconds in), and the person's next-step
   line says what's coming at each point. */

test("an intro is edited, approved, cancelled in its grace period, approved again and sent; the follow-up goes on schedule", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, {
        autonomy: "intros",
        sequence: INTRO_AND_FOLLOW_UP,
    });
    const [person] = await sourced(request, account, search.id);
    const name = must(person).person_name;
    const candidate = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    await waitForDecisions(request, account, "message", 1, { candidate });

    await openAs(page, account, "/needs?tab=drafts");
    const card = draftCard(page, name);
    await expect(card).toBeVisible();
    await expect(card).toContainText(`Intro email to ${name}`);
    await expect(card.getByTestId("draft-status")).toHaveText("Waiting for your approval");

    // Edit the body and save.
    await card.getByRole("button", { name: "Edit" }).click();
    const body = card.getByRole("form", { name: "Edit draft" }).getByLabel("Message");
    await body.fill(
        "Hi there, a short note about a data role at Lakeview. Would you be open to a chat this week?",
    );
    await card.getByRole("button", { name: "Save" }).click();
    await expect(card.getByRole("status")).toHaveText("Your changes are saved.");
    await expect(card.getByTestId("draft-body")).toContainText(
        "a short note about a data role at Lakeview",
    );

    // Approve, then cancel inside the grace period: back to a draft, asked again, nothing sent.
    await card.getByRole("button", { name: "Approve and send" }).click();
    await card.getByRole("button", { name: "Cancel send" }).click();
    await expect(card.getByRole("status")).toHaveText(
        "Cancelled. It's back to a draft for you to approve, edit or discard.",
    );
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        waitsOnRecruiter,
        30_000,
        "the draft asked about again",
    );
    expect(await sentTo(request, account, candidate)).toHaveLength(0);
    expect(
        (await messagesOf(request, account, candidate)).find((m) => m.key === "step:0")?.status,
    ).toBe("draft");

    // Approve again: it goes once the grace period ends.
    await page.reload();
    await draftCard(page, name).getByRole("button", { name: "Approve and send" }).click();
    const [sent] = await waitForSent(request, account, candidate);
    expect(must(sent).text).toContain("a short note about a data role at Lakeview");
    expect(must(sent).unsubscribe_url).toMatch(/\/u\//);

    // The person's next-step line: waiting for a reply, then the follow-up, which sends alone.
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        (r) => r.stage === "contacted" && /^Follow-up to \S+ sends/.test(r.next_step_line),
        30_000,
        "the follow-up scheduled",
    );
    await openAs(page, account, `/people?candidate=${candidate}`);
    const sheet = personSheet(page);
    await expect(sheet.getByTestId("next-step")).toContainText(
        new RegExp(`Follow-up to ${firstName(name)} sends .* unless ${firstName(name)} replies`),
    );
    await expect(sheet.getByRole("button", { name: "Send now" })).toBeVisible();

    await waitForSent(request, account, candidate, 2, 45_000);
    expect(
        (await openDecisions(request, account, { kind: "message" })).filter(
            (d) => d.candidate_id === candidate,
        ),
    ).toHaveLength(0);
    await page.reload();
    await expect(personSheet(page).getByTestId("next-step")).toContainText(
        /Waiting for \S+ reply|Nothing is planned/,
        { timeout: 15_000 },
    );
    expect((await candidateRow(request, account, search.id, candidate)).stage).toBe("contacted");
});

test("Send now brings a follow-up days away forward and sends it straight away", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, {
        autonomy: "intros",
        sequence: [
            { day: 0, channel: "email", label: "Intro" },
            { day: 30, channel: "email", label: "Follow-up" },
        ],
    });
    const [person] = await sourced(request, account, search.id);
    const candidate = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    const [intro] = await waitForDecisions(request, account, "message", 1, { candidate });
    await resolve(request, account, must(intro).id, "approve");
    await waitForSent(request, account, candidate);
    // Day 30 is three minutes away under TIME_SCALE; the follow-up waits for it.
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        (r) => r.next_step?.kind === "wait_reply",
        30_000,
        "waiting for a reply",
    );

    await openAs(page, account, `/people?candidate=${candidate}`);
    const sheet = personSheet(page);
    await sheet.getByRole("button", { name: "Send now" }).click();
    await expect(sheet.getByRole("status")).toHaveText("Sending now.");
    await waitForSent(request, account, candidate, 2, 20_000);
});

test("a discarded intro sends nothing and skips the person", async ({ page, request }) => {
    const { account, search } = await readyRecruiter(request, { autonomy: "intros" });
    const [person] = await sourced(request, account, search.id);
    const name = must(person).person_name;
    const candidate = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    await waitForDecisions(request, account, "message", 1, { candidate });

    await openAs(page, account, "/needs?tab=drafts");
    const card = draftCard(page, name);
    await card.getByRole("button", { name: "Discard" }).click();
    await expect(card).toContainText(
        `Discard this intro? Nothing will be sent, and ${name} moves to Skipped.`,
    );
    await card.getByRole("button", { name: "Discard" }).click();
    await expect(card.getByTestId("draft-status")).toHaveText("Discarded. Nothing was sent.");
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        (row) => finished(row) && row.stage === "skipped",
        30_000,
        "the person skipped",
    );
    expect(await sentTo(request, account, candidate)).toHaveLength(0);
    expect(
        (await openDecisions(request, account, { kind: "message" })).filter(
            (d) => d.candidate_id === candidate,
        ),
    ).toHaveLength(0);
});

test("a draft edited then cancelled, or left with Escape, stays as it was; Keep it keeps it; with Gmail gone it points to Settings", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros" });
    const [person] = await sourced(request, account, search.id);
    const name = must(person).person_name;
    const candidate = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    await waitForDecisions(request, account, "message", 1, { candidate });
    const stored = async () =>
        must((await messagesOf(request, account, candidate)).find((m) => m.key === "step:0"));
    const before = await stored();

    await openAs(page, account, "/needs?tab=drafts");
    const card = draftCard(page, name);
    const shown = await card.getByTestId("draft-body").innerText();
    const form = card.getByRole("form", { name: "Edit draft" });

    await card.getByRole("button", { name: "Edit" }).click();
    await form.getByLabel("Message").fill("Something else entirely.");
    await form.getByLabel("Subject").fill("A different subject");
    await card.getByRole("button", { name: "Cancel" }).click();
    await expect(form).toHaveCount(0);
    await expect(card.getByTestId("draft-body")).toHaveText(shown);

    await card.getByRole("button", { name: "Edit" }).click();
    await form.getByLabel("Message").fill("Something else entirely.");
    await page.keyboard.press("Escape");
    await expect(form).toHaveCount(0);
    await expect(card).toBeFocused();
    await expect(card.getByTestId("draft-body")).toHaveText(shown);

    await card.getByRole("button", { name: "Discard" }).click();
    await expect(card).toContainText("Discard this intro?");
    await card.getByRole("button", { name: "Keep it" }).click();
    await expect(card).not.toContainText("Discard this intro?");
    await expect(card.getByTestId("draft-status")).toHaveText("Waiting for your approval");

    const after = await stored();
    expect({ subject: after.subject, body: after.body, status: after.status }).toEqual({
        subject: before.subject,
        body: before.body,
        status: "draft",
    });
    expect(
        (await openDecisions(request, account, { kind: "message" })).filter(
            (d) => d.candidate_id === candidate,
        ),
    ).toHaveLength(1);

    // Gmail disconnected in Settings: the draft can't send, and its status line links there.
    await page.goto("/settings");
    const gmail = page.getByRole("region", { name: "Gmail" });
    await gmail.getByRole("button", { name: "Disconnect" }).click();
    await gmail.getByRole("button", { name: "Disconnect" }).last().click();
    await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
    await page.goto("/needs?tab=drafts");
    const status = draftCard(page, name).getByTestId("draft-status");
    await expect(status).toContainText("Gmail");
    await status.getByRole("link", { name: "Open Settings" }).click();
    await expect(page).toHaveURL(/\/settings$/);
    await expect(
        page.getByRole("region", { name: "Gmail" }).getByRole("button", { name: "Connect Gmail" }),
    ).toBeVisible();
    expect(await sentTo(request, account, candidate)).toHaveLength(0);
});

test("moving a waiting follow-up earlier on the plan card reaches the person, and it goes on its new day", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId } = await contactedCandidate(request, {
        sequence: [
            { day: 0, channel: "email", label: "Intro" },
            { day: 30, channel: "email", label: "Follow-up" },
        ],
    });
    const before = await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        (r) => r.next_step?.kind === "wait_reply" && r.next_step.label.startsWith("Follow-up"),
        30_000,
        "the day-30 follow-up waiting",
    );

    await openAs(page, account, `/searches/${search.id}?view=plan`);
    const sequence = planCard(page, search.title).getByRole("region", {
        name: "Sequence",
        exact: true,
    });
    await sequence.getByRole("button", { name: "Edit sequence" }).click();
    await sequence.getByLabel("Day for step 2").fill("1");
    await sequence.getByRole("button", { name: "Save" }).click();
    await expect(sequence).toContainText("Day 1");

    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        (r) => r.next_step?.at !== before.next_step?.at,
        20_000,
        "the next step moved",
    );
    await waitForSent(request, account, candidateId, 2, 20_000);
});

test("an email step after a LinkedIn note the recruiter sent goes once, on its day counted from the intro", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, {
        autonomy: "intros",
        sequence: [
            { day: 0, channel: "email", label: "Intro" },
            { day: 1, channel: "linkedin", label: "Connection note" },
            { day: 2, channel: "email", label: "Follow-up" },
        ],
    });
    const [person] = await sourced(request, account, search.id);
    const name = must(person).person_name;
    const candidate = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    const [intro] = await waitForDecisions(request, account, "message", 1, { candidate });
    await resolve(request, account, must(intro).id, "approve");
    await waitForSent(request, account, candidate);
    await waitForDecisions(request, account, "message", 1, { candidate }, 45_000);

    await openAs(page, account, "/needs?tab=drafts");
    const note = draftCard(page, name);
    await expect(note.getByTestId("draft-status")).toHaveText("You send this one on LinkedIn.");
    await note.getByRole("button", { name: "I sent it" }).click();
    await expect(note.getByRole("status")).toContainText("Marked sent.");

    const [followUp] = await waitForSent(request, account, candidate, 2, 45_000);
    expect(must(followUp).subject).not.toBe("");
    const sent = await messagesOf(request, account, candidate);
    const at = (key: string) =>
        Date.parse(must(sent.find((m) => m.key === key)?.sent_at, `${key} sent`));
    // Day 2 is twelve seconds after the intro under TIME_SCALE.
    expect(at("step:2") - at("step:0")).toBeGreaterThanOrEqual(11_000);
    await holds(
        () => sentTo(request, account, candidate),
        (rows) => rows.length === 2,
        Date.now() + 6_000,
        "the follow-up sent once",
    );
});

test("taking a waiting follow-up out of the sequence takes its draft out of Needs you", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, name } = await contactedCandidate(request, {
        autonomy: "everything",
        sequence: [
            { day: 0, channel: "email", label: "Intro" },
            { day: 30, channel: "email", label: "Follow-up" },
        ],
    });
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        (r) => r.next_step?.kind === "wait_reply",
        30_000,
        "waiting for a reply",
    );

    // Send now drafts the follow-up, and under Review everything it waits for approval.
    await openAs(page, account, `/people?candidate=${candidateId}`);
    const sheet = personSheet(page);
    await sheet.getByRole("button", { name: "Send now" }).click();
    await expect(sheet.getByRole("status")).toHaveText("Sending now.");
    await waitForDecisions(request, account, "message", 1, { candidate: candidateId });
    await page.goto("/needs?tab=drafts");
    await expect(draftCard(page, name)).toBeVisible();

    await page.goto(`/searches/${search.id}?view=plan`);
    const sequence = planCard(page, search.title).getByRole("region", {
        name: "Sequence",
        exact: true,
    });
    await sequence.getByRole("button", { name: "Edit sequence" }).click();
    await sequence.getByRole("button", { name: "Remove step 2" }).click();
    await sequence.getByRole("button", { name: "Save" }).click();
    await expect(sequence).not.toContainText("Follow-up");

    await expect
        .poll(async () => (await openDecisions(request, account, { kind: "message" })).length)
        .toBe(0);
    await page.goto("/needs?tab=drafts");
    await expect(draftCard(page, name)).toHaveCount(0);
    await page.goto(`/people?candidate=${candidateId}`);
    await expect(personSheet(page).getByTestId("next-step")).not.toContainText("Waiting for you");
    expect(
        (await messagesOf(request, account, candidateId)).find((m) => m.key === "step:1")?.status,
    ).toBe("cancelled");
    expect(await sentTo(request, account, candidateId)).toHaveLength(1);
});
