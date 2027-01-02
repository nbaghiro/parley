import {
    expect,
    test,
    candidateRow,
    changeRules,
    contactedCandidate,
    deliver,
    draftCard,
    eventually,
    messagesOf,
    openAs,
    outboxOf,
    personSheet,
    replyCard,
    quietAroundNow,
    quietEndingSoon,
    readyRecruiter,
    resolve,
    sentTo,
    sourced,
    waitForCandidate,
    waitForDecisions,
    waitForSent,
    holds,
    heldForLater,
} from "./helpers";
import { must } from "../src/test/helpers";

/* The mailbox's limits hold sends at every autonomy level: quiet hours and the daily limit both
   wait on the real clock (TIME_SCALE doesn't shorten them), so an approved email stays approved
   with the time it will go, and nothing reaches Gmail. Send now doesn't skip them, so the person
   sheet doesn't offer it while they hold an email. Changing the limits in Ground rules wakes the
   held sends, which go once the new rules allow them. */

test("an intro approved in quiet hours waits, Send now isn't offered, and ending them in Ground rules sends it", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { quiet: quietAroundNow() });
    const [person] = await sourced(request, account, search.id);
    const candidate = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    const [intro] = await waitForDecisions(request, account, "message", 1, { candidate });
    await resolve(request, account, must(intro).id, "approve");

    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        heldForLater,
        30_000,
        "the send held until quiet hours end",
    );
    expect(await sentTo(request, account, candidate)).toHaveLength(0);
    expect(
        (await messagesOf(request, account, candidate)).find((m) => m.key === "step:0")?.status,
    ).toBe("approved");

    await openAs(page, account, `/people?candidate=${candidate}`);
    const sheet = personSheet(page);
    await expect(sheet.getByTestId("next-step")).toContainText(/^Intro to \S+ sends /);
    await sheet.getByRole("button", { name: "Edit" }).click();
    await expect(
        draftCard(sheet, must(person).person_name).getByTestId("draft-status"),
    ).toContainText("It's within your quiet hours, so this goes at ");
    await expect(sheet.getByRole("button", { name: "Send now" })).toHaveCount(0);
    expect(await sentTo(request, account, candidate)).toHaveLength(0);

    // The same start and end mean no quiet hours.
    await page.goto("/rules");
    await expect(page.getByTestId("quiet-now")).toContainText("It's quiet hours now");
    await page.getByLabel("Don't send between").fill("00:00");
    await page.getByLabel("and", { exact: true }).fill("00:00");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(page.getByTestId("quiet-now")).toContainText("It isn't quiet hours now.");
    await waitForSent(request, account, candidate, 1, 20_000);
});

test.describe("in the recruiter's time zone", () => {
    // The card reads the time in the browser's zone and the sheet in the recruiter's.
    test.use({ timezoneId: "America/Toronto" });

    test("an intro approved in Needs you during quiet hours names when they end, the same time as the person sheet", async ({
        page,
        request,
    }) => {
        test.slow();
        const { account, search } = await readyRecruiter(request, { quiet: quietAroundNow() });
        const [person] = await sourced(request, account, search.id);
        const name = must(person).person_name;
        const candidate = must(must(person).candidate_id);
        await resolve(request, account, must(person).id, "approve");
        await waitForDecisions(request, account, "message", 1, { candidate });

        await openAs(page, account, "/needs?tab=drafts");
        const card = draftCard(page, name);
        await card.getByRole("button", { name: "Approve and send" }).click();
        const status = card.getByTestId("draft-status");
        await expect(status).toContainText(
            /^Approved\. It's within your quiet hours, so this goes at /,
        );
        const clock = /\d{1,2}:\d{2} [AP]M/;
        const onCard = must(clock.exec(await status.innerText()))[0];

        await page.goto(`/people?candidate=${candidate}`);
        await expect(personSheet(page).getByTestId("next-step")).toContainText(
            new RegExp(`^Intro to \\S+ sends (today|tomorrow) ${onCard} unless`),
        );
        expect(await sentTo(request, account, candidate)).toHaveLength(0);
    });

    test("an answer sent in quiet hours names when they end on its card, the timeline and the person's next step", async ({
        page,
        request,
    }) => {
        test.slow();
        const { account, candidateId, name } = await contactedCandidate(request);
        await changeRules(request, account, (rules) => ({
            ...rules,
            quiet_hours: quietAroundNow(),
        }));
        await deliver(
            request,
            account,
            candidateId,
            "What does the on-call rotation look like on this team?",
        );
        await waitForDecisions(request, account, "reply", 1, { candidate: candidateId });

        await openAs(page, account, "/needs?tab=replies");
        const card = replyCard(page, name);
        await card.getByRole("button", { name: "Send answer" }).click();
        const status = card.getByTestId("reply-status");
        await expect(status).toContainText(
            /^Approved\. It's within your quiet hours, so this goes at /,
        );
        const clock = /\d{1,2}:\d{2} [AP]M/;
        const onCard = must(clock.exec(await status.innerText()))[0];

        await page.goto(`/people?candidate=${candidateId}`);
        const sheet = personSheet(page);
        await expect(sheet.getByTestId("next-step")).toContainText(
            new RegExp(`^Answer to \\S+ sends (today|tomorrow) ${onCard}(?! unless)`),
        );
        const timeline = sheet.getByRole("list", { name: "Sent, received and scheduled" });
        await expect(timeline).toContainText(`Sends `);
        await expect(timeline).toContainText(onCard);
        expect(await sentTo(request, account, candidateId)).toHaveLength(1);
    });

    test("an intro approved in quiet hours goes at the time its card shows, not a grace period after it", async ({
        page,
        request,
    }) => {
        test.setTimeout(240_000);
        const quiet = quietEndingSoon();
        const { account, search } = await readyRecruiter(request, { quiet });
        const [person] = await sourced(request, account, search.id);
        const candidate = must(must(person).candidate_id);
        await resolve(request, account, must(person).id, "approve");
        await waitForDecisions(request, account, "message", 1, { candidate });

        await openAs(page, account, "/needs?tab=drafts");
        const card = draftCard(page, must(person).person_name);
        await card.getByRole("button", { name: "Approve and send" }).click();
        const hour = Number(quiet.to.slice(0, 2));
        const shown = `${String(hour % 12 || 12)}:${quiet.to.slice(3)} ${hour < 12 ? "AM" : "PM"}`;
        await expect(card.getByTestId("draft-status")).toContainText(
            new RegExp(`quiet hours, so this goes at ${shown}\\. Cancel stops it\\.`),
        );

        await waitForSent(request, account, candidate, 1, 180_000);
        const intro = must(
            (await messagesOf(request, account, candidate)).find((m) => m.key === "step:0"),
        );
        const due = Date.parse(must(intro.due_at));
        const sent = Date.parse(must(intro.sent_at));
        // The grace period is four seconds here: an intro that waited it out again would be later.
        expect(sent - due).toBeGreaterThanOrEqual(0);
        expect(sent - due).toBeLessThan(3_000);
    });
});

test("the daily limit holds the next intro once today's sends are used, and raising it sends it", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { dailyLimit: 1, target: 20 });
    const asked = await sourced(request, account, search.id, 2);
    const [a, b] = asked.map((d) => must(d.candidate_id));
    for (const d of asked.slice(0, 2)) await resolve(request, account, d.id, "approve");
    const intros = await waitForDecisions(request, account, "message", 2, { search: search.id });
    for (const d of intros.filter((i) => i.candidate_id === a || i.candidate_id === b))
        await resolve(request, account, d.id, "approve");

    const [first] = await eventually(
        () => outboxOf(request, account),
        (rows) => rows.length > 0,
        45_000,
        "the first intro sent",
    );
    const held = must(first).candidate_id === a ? must(b) : must(a);
    await waitForCandidate(
        request,
        account,
        search.id,
        held,
        heldForLater,
        30_000,
        "the second intro held until tomorrow",
    );
    expect(await outboxOf(request, account)).toHaveLength(1);
    expect((await candidateRow(request, account, search.id, held)).stage).toBe("approved");

    // The person sheet says it goes tomorrow and why, and offers no Send now.
    await openAs(page, account, `/people?candidate=${held}`);
    const sheet = personSheet(page);
    await expect(sheet.getByTestId("next-step")).toContainText(
        /^Intro to \S+ sends tomorrow 12:00 AM unless/,
    );
    await expect(sheet.getByRole("button", { name: "Send now" })).toHaveCount(0);
    await sheet.getByRole("button", { name: "Edit" }).click();
    const name = must(asked.find((d) => d.candidate_id === held)).person_name;
    await expect(draftCard(sheet, name).getByTestId("draft-status")).toContainText(
        "Approved. You've reached today's limit of 1 email, so this goes tomorrow. Cancel stops it.",
    );

    // Ground rules says the limit is used; raising it lets the held intro go.
    await page.goto("/rules");
    await expect(page.getByRole("main")).toContainText("1 of 1 sent today");
    await page.getByLabel("Send at most").fill("5");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await waitForSent(request, account, held, 1, 20_000);
});

test("an intro held by quiet hours is cancelled from the person sheet, and ending quiet hours sends nothing", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { quiet: quietAroundNow() });
    const [person] = await sourced(request, account, search.id);
    const name = must(person).person_name;
    const candidate = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    const [intro] = await waitForDecisions(request, account, "message", 1, { candidate });
    await resolve(request, account, must(intro).id, "approve");
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        heldForLater,
        30_000,
        "the send held until quiet hours end",
    );

    await openAs(page, account, `/people?candidate=${candidate}`);
    const sheet = personSheet(page);
    const next = sheet.getByTestId("next-step");
    await expect(next).toContainText(/^Intro to \S+ sends /);
    await next.getByRole("button", { name: "Cancel", exact: true }).click();
    await expect(sheet.getByRole("status")).toHaveText(
        "Cancelled. The message is back to a draft for you to approve or discard.",
    );
    await expect(next.getByRole("button", { name: "Cancel", exact: true })).toHaveCount(0);
    expect(
        (await messagesOf(request, account, candidate)).find((m) => m.key === "step:0")?.status,
    ).toBe("draft");
    await waitForDecisions(request, account, "message", 1, { candidate });

    // Quiet hours end; the intro is a draft again, so nothing goes.
    await page.goto("/rules");
    await page.getByLabel("Don't send between").fill("00:00");
    await page.getByLabel("and", { exact: true }).fill("00:00");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(page.getByTestId("quiet-now")).toContainText("It isn't quiet hours now.");
    await holds(
        () => sentTo(request, account, candidate),
        (rows) => rows.length === 0,
        Date.now() + 8_000,
        "nothing sent",
    );
    await page.goto("/needs?tab=drafts");
    await expect(draftCard(page, name).getByTestId("draft-status")).toHaveText(
        "Waiting for your approval",
    );
});
