import {
    expect,
    test,
    apiAs,
    ok,
    candidateRow,
    messagesOf,
    contactedCandidate,
    openSearchMenu,
    deliver,
    draftCard,
    eventually,
    gmailSent,
    parleyTurns,
    firstName,
    openAs,
    personCard,
    personSheet,
    planCard,
    readyRecruiter,
    replyCard,
    resolve,
    sentTo,
    sourced,
    todayHeading,
    waitForCandidate,
    waitForDecisions,
} from "./helpers";
import { must } from "../src/test/helpers";

/* Handing a person over: the recruiter takes over from the person sheet or from a reply card,
   and Parley stops writing to them. LinkedIn steps are always the recruiter's to send: the draft
   waits, Copy and open puts the note on the clipboard and opens their profile, "I sent it"
   records it, and a reply they got on LinkedIn is added from the sheet, read like any other and
   answered on LinkedIn by the recruiter. */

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

    // While the question waits, the person sheet holds the reply card under Waiting on you.
    await openAs(page, account, `/people?candidate=${candidateId}`);
    const waiting = personSheet(page).getByRole("region", { name: "Waiting on you" });
    await expect(replyCard(waiting, name)).toBeVisible();

    await page.goto("/needs?tab=replies");
    const card = replyCard(page, name);
    await card.getByRole("button", { name: "Take over", exact: true }).click();
    await expect(card).toContainText("Take over from Parley?");
    await card.getByRole("button", { name: "Take over", exact: true }).last().click();
    await expect(card.getByRole("status")).toHaveText(`${firstName(name)} is handed to you.`);
    await expect
        .poll(async () => (await candidateRow(request, account, search.id, candidateId)).stage)
        .toBe("handed_off");
    expect(await sentTo(request, account, candidateId)).toHaveLength(1);

    // Once taken over, the reply is history: it's in the timeline, and nothing waits on the recruiter.
    await page.goto(`/people?candidate=${candidateId}`);
    const sheet = personSheet(page);
    await expect(
        sheet
            .getByRole("list", { name: "Sent, received and scheduled" })
            .getByRole("listitem")
            .filter({ hasText: "Replied" }),
    ).toHaveCount(1);
    await expect(sheet.getByRole("region", { name: "Waiting on you" })).toHaveCount(0);
    await expect(sheet.getByRole("button", { name: "Take over", exact: true })).toHaveCount(0);

    // Activity says it once.
    await page.goto("/activity");
    await expect(
        page.getByRole("main").getByRole("button", {
            name: `Took over the conversation with ${name}`,
            exact: true,
        }),
    ).toHaveCount(1);
});

test("a hand-off marked handled leaves the person sheet with nothing waiting and no reply actions", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, name } = await contactedCandidate(request);
    await deliver(request, account, candidateId, "Sounds good, I'm interested. Happy to talk.");
    await waitForDecisions(request, account, "handoff", 1, { candidate: candidateId });

    await openAs(page, account, "/needs?tab=handoffs");
    const card = personCard(page, name);
    await card.getByRole("button", { name: "Mark handled" }).click();
    await expect(card.getByRole("status")).toHaveText(`Marked handled. ${name} is off Needs you.`);
    await expect
        .poll(async () => (await candidateRow(request, account, search.id, candidateId)).stage)
        .toBe("handed_off");

    await page.goto(`/people?candidate=${candidateId}`);
    const sheet = personSheet(page);
    await expect(
        sheet
            .getByRole("list", { name: "Sent, received and scheduled" })
            .getByRole("listitem")
            .filter({ hasText: "Replied" }),
    ).toHaveCount(1);
    await expect(sheet.getByRole("region", { name: "Waiting on you" })).toHaveCount(0);
    await expect(sheet.getByRole("button", { name: "Take over", exact: true })).toHaveCount(0);
    await expect(sheet.getByRole("button", { name: "Not now", exact: true })).toHaveCount(0);

    // Activity says it was marked handled, not that the recruiter took over.
    await page.goto("/activity");
    const main = page.getByRole("main");
    await expect(main).toContainText(`Marked the hand-off of ${name} handled`);
    await expect(main).not.toContainText("Took over");
});

test("a waiting hand-off counts as Handed off on Today, People and the search, and someone who replied still counts as Contacted", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, name } = await contactedCandidate(request);
    await deliver(request, account, candidateId, "Sounds good, I'm interested. Happy to talk.");
    await waitForDecisions(request, account, "handoff", 1, { candidate: candidateId });

    await openAs(page, account);
    await expect(todayHeading(page, account.name)).toBeVisible();
    await page.getByRole("button", { name: "This week" }).click();
    const funnel = page
        .getByRole("dialog", { name: "This week" })
        .getByRole("list", { name: "Funnel" });
    await expect(funnel.locator('[data-funnel="contacted"]')).toContainText("1");
    await expect(funnel.locator('[data-funnel="handed_off"]')).toContainText("1");
    await page.keyboard.press("Escape");

    await page.goto("/people");
    const tabs = page.getByRole("tablist", { name: "Stages" });
    const list = page.getByRole("list", { name: "People" });
    await expect(tabs.getByRole("tab", { name: /^Contacted/ })).toHaveText("Contacted1");
    await expect(tabs.getByRole("tab", { name: /^Handed off/ })).toHaveText("Handed off1");
    await tabs.getByRole("tab", { name: /^Contacted/ }).click();
    await expect(list.getByRole("listitem")).toHaveCount(1);
    await expect(list).toContainText(name);
    await tabs.getByRole("tab", { name: /^Handed off/ }).click();
    await expect(list.getByRole("listitem")).toHaveCount(1);
    await expect(list.getByRole("listitem")).toContainText("Handed to you");

    await page.goto(`/searches/${search.id}`);
    const strip = (await openSearchMenu(page)).getByRole("list", { name: "Pipeline" });
    await expect(strip.getByRole("button", { name: /Contacted$/ })).toHaveText("1Contacted");
    await expect(strip.getByRole("button", { name: /Handed off$/ })).toHaveText("1Handed off");

    // It still waits on the recruiter in Needs you.
    await page.goto("/needs?tab=handoffs");
    await expect(
        personCard(page, name).getByRole("button", { name: "Mark handled" }),
    ).toBeVisible();
});

test("a question about pay is handed over naming the rule, in the thread and in the email to the recruiter", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, name } = await contactedCandidate(request);
    await deliver(request, account, candidateId, "What's the salary range for this one?");
    await waitForDecisions(request, account, "handoff", 1, { candidate: candidateId });
    const notes = await eventually(
        async () => (await gmailSent(request, account)).filter((e) => e.to === account.email),
        (found) => found.length === 1,
        20_000,
        "the recruiter emailed",
    );
    expect(must(notes[0]).subject).toBe(`${name} asks about pay (${search.title})`);

    await openAs(page, account, `/searches/${search.id}`);
    const update = parleyTurns(page, "update").filter({ has: personCard(page, name) });
    await expect(update.first()).toContainText(
        `${name} asks about pay, so Parley handed them to you.`,
    );
    await expect(update.first()).not.toContainText("ready to talk");
});

test("an InMail chosen for a step on the plan card is drafted with a subject, refused past LinkedIn's limit, copied a part at a time from the person sheet and marked sent onto the timeline", async ({
    page,
    request,
}) => {
    test.slow();
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    const { account, search } = await readyRecruiter(request, { autonomy: "intros" });

    await openAs(page, account, `/searches/${search.id}?view=plan`);
    const sequence = planCard(page, search.title).getByRole("region", {
        name: "Sequence",
        exact: true,
    });
    await sequence.getByRole("button", { name: "Edit sequence" }).click();
    await sequence.getByLabel("Channel for step 1").selectOption({ label: "LinkedIn InMail" });
    await sequence.getByLabel("Label for step 1").fill("InMail");
    await sequence.getByRole("button", { name: "Save" }).click();
    await expect(sequence.getByRole("button", { name: "Edit sequence" })).toBeVisible();
    await expect(sequence).toContainText("InMail");

    const [person] = await sourced(request, account, search.id);
    const candidateId = must(must(person).candidate_id);
    const name = must(person).person_name;
    await resolve(request, account, must(person).id, "approve");
    await waitForDecisions(request, account, "message", 1, { candidate: candidateId });

    await page.goto("/needs?tab=drafts");
    const card = draftCard(page, name);
    await expect(card).toHaveAccessibleName(`LinkedIn InMail to ${name}`);
    await expect(card.getByTestId("draft-status")).toHaveText("You send this one on LinkedIn.");
    const subject = await card.getByTestId("draft-subject").innerText();
    expect(subject).not.toBe("");
    const body = await card.getByTestId("draft-body").innerText();
    expect(body.length).toBeGreaterThan(300);
    await expect(card.getByRole("button", { name: "Approve and send" })).toHaveCount(0);

    // LinkedIn takes 1,900 characters in an InMail, so a longer message isn't saved.
    await card.getByRole("button", { name: "Edit" }).click();
    const form = card.getByRole("form", { name: "Edit draft" });
    await form.getByLabel("Message").fill("x".repeat(1_901));
    await card.getByRole("button", { name: "Save" }).click();
    await expect(form.getByRole("alert")).toHaveText(
        "InMails are limited to 1,900 characters. This one has 1,901.",
    );
    await card.getByRole("button", { name: "Cancel" }).click();
    await expect(card.getByTestId("draft-body")).toHaveText(body);

    await page.goto(`/people?candidate=${candidateId}`);
    const sheet = personSheet(page);
    const inmail = draftCard(sheet, name);
    await inmail.getByRole("button", { name: "Copy subject" }).click();
    await expect(inmail.getByRole("status")).toHaveText(
        "The subject is copied. Paste it into the InMail on LinkedIn.",
    );
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(subject);
    await inmail.getByRole("button", { name: "Copy message" }).click();
    await expect(inmail.getByRole("status")).toHaveText(
        "The message is copied. Paste it into the InMail, send it, then mark it sent here.",
    );
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(body);
    await inmail.getByRole("button", { name: "I sent it" }).click();
    await expect(inmail.getByRole("status")).toHaveText(`Marked sent. ${name} is now contacted.`);
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        (r) => r.stage === "contacted",
        20_000,
        "contacted",
    );

    await page.reload();
    const row = sheet.getByRole("region", { name: "Timeline" }).getByRole("listitem").filter({
        hasText: subject,
    });
    await expect(row).toHaveAttribute("data-status", "sent");
    await expect(row).toContainText("Sent");
    expect(await sentTo(request, account, candidateId)).toHaveLength(0);
});

test("a LinkedIn step waits for the recruiter: Copy and open puts the note on the clipboard and opens the profile, I sent it records it, and a LinkedIn reply is answered and marked sent there", async ({
    page,
    request,
}) => {
    test.slow();
    const context = page.context();
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    // The profile opens in a new tab; LinkedIn itself is stubbed so the spec never reaches it.
    await context.route(/^https?:\/\/([a-z]+\.)?linkedin\.com\//, (route) =>
        route.fulfill({ contentType: "text/html", body: "<title>LinkedIn</title>" }),
    );
    const { account, search } = await readyRecruiter(request, {
        autonomy: "intros",
        sequence: [{ day: 0, channel: "linkedin", label: "Connection note" }],
    });
    const [person] = await sourced(request, account, search.id);
    const candidateId = must(must(person).candidate_id);
    const name = must(person).person_name;
    const profile = await ok(
        apiAs(request, account).GET("/api/people/{person_id}", {
            params: { path: { person_id: must(must(person).person_id) } },
        }),
    );
    const linkedin = must(profile.reach.linkedin);
    await resolve(request, account, must(person).id, "approve");
    await waitForDecisions(request, account, "message", 1, { candidate: candidateId });

    // LinkedIn always waits for the recruiter: Parley never sends there.
    await openAs(page, account, "/needs?tab=drafts");
    const card = draftCard(page, name);
    await expect(card.getByTestId("draft-status")).toHaveText("You send this one on LinkedIn.");
    const note = await card.getByTestId("draft-body").innerText();
    const popup = context.waitForEvent("page");
    await card.getByRole("button", { name: "Copy and open LinkedIn" }).click();
    const tab = await popup;
    expect(tab.url()).toBe(
        new URL(/^https?:\/\//.test(linkedin) ? linkedin : `https://${linkedin}`).href,
    );
    await tab.close();
    await expect(card.getByRole("status")).toHaveText(
        "The note is copied. Paste it into LinkedIn, send it, then mark it sent here.",
    );
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(note);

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

    // Their question came on LinkedIn: the recruiter adds it, and Parley drafts an answer to send there.
    await page.goto(`/people?candidate=${candidateId}`);
    const sheet = personSheet(page);
    const addReply = async (text: string) => {
        await sheet.getByRole("button", { name: "Add a reply from LinkedIn" }).click();
        await sheet.getByLabel(`What ${firstName(name)} wrote on LinkedIn`).fill(text);
        await sheet.getByRole("button", { name: "Add reply" }).click();
        await expect(sheet.getByRole("status")).toContainText("Parley is reading the reply");
    };
    await addReply("Thanks. What does the on-call rotation look like on this team?");
    await waitForDecisions(request, account, "reply", 1, { candidate: candidateId });
    await page.goto("/needs?tab=replies");
    const reply = replyCard(page, name);
    const answer = reply.getByRole("group", { name: "Parley's answer" });
    await expect(answer).toContainText("to send on LinkedIn");
    const drafted = await reply.getByTestId("reply-answer").innerText();
    await reply.getByRole("button", { name: "Copy", exact: true }).click();
    await expect(reply.getByRole("status")).toHaveText(
        `Copied. Send it to ${firstName(name)} on LinkedIn, then mark it sent.`,
    );
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(drafted);
    await reply.getByRole("button", { name: "Mark sent" }).click();
    await expect(reply.getByRole("status")).toHaveText("Marked sent.");
    await expect
        .poll(async () =>
            (await messagesOf(request, account, candidateId))
                .filter((m) => m.direction === "out" && m.channel === "linkedin")
                .map((m) => m.status),
        )
        .toEqual(["sent", "sent"]);
    expect(await sentTo(request, account, candidateId)).toHaveLength(0);

    // A later answer on LinkedIn is read like any other.
    await page.goto(`/people?candidate=${candidateId}`);
    await addReply("Thanks, but I'm not interested.");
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
