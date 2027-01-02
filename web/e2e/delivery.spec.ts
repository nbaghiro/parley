import type { APIRequestContext } from "@playwright/test";

import {
    expect,
    test,
    INTRO_AND_FOLLOW_UP,
    apiAs,
    endQuietHours,
    draftCard,
    finished,
    holds,
    messagesOf,
    ok,
    openAs,
    openDecisions,
    personSheet,
    quietAroundNow,
    readyRecruiter,
    resolve,
    sentTo,
    sourced,
    waitForCandidate,
    waitForDecisions,
    waitForSent,
    type SeededAccount,
    heldForLater,
} from "./helpers";
import { must } from "../src/test/helpers";

/* What reaches Gmail when the send itself goes wrong or the recruiter changes something while an
   approved email waits. Every count here is what the fake Gmail stored in the sender's mailbox
   (GET /api/dev/gmail/sent), not what Parley's database says it sent.

   - Gmail takes the email but its answer is lost: the retry finds it in Sent and records it, so
     the person gets it once and the follow-up is scheduled from it.
   - Gmail never answers: nothing is sent twice.
   - Gmail is disconnected while an intro is held for quiet hours: nothing goes while it's
     disconnected, and the intro goes once after it's connected again.
   - The person is added to Never contact while their intro is held: nothing goes, the intro is
     cancelled and nothing about them is left to answer. */

interface Held {
    account: SeededAccount;
    searchId: string;
    candidate: string;
    name: string;
    personId: string;
}

/** A recruiter whose first person's intro is approved and held by quiet hours. */
async function heldIntro(request: APIRequestContext): Promise<Held> {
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
    return {
        account,
        searchId: search.id,
        candidate,
        name: must(person).person_name,
        personId: must(must(person).person_id),
    };
}

async function intro(request: APIRequestContext, account: SeededAccount, candidate: string) {
    return must(
        (await messagesOf(request, account, candidate)).find((m) => m.key === "step:0"),
        "the intro",
    );
}

test("Gmail takes the intro but its answer is lost: one email, recorded as sent, and the follow-up goes once on its day", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, {
        gmail: "fake-gmail-lost-answer",
        sequence: INTRO_AND_FOLLOW_UP,
    });
    const [person] = await sourced(request, account, search.id);
    const candidate = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    const [decision] = await waitForDecisions(request, account, "message", 1, { candidate });
    await resolve(request, account, must(decision).id, "approve");

    // The retry looks in Sent, finds it and records it rather than sending again.
    await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        (r) => r.stage === "contacted" && /^Follow-up to \S+ sends/.test(r.next_step_line),
        45_000,
        "the intro recorded and the follow-up scheduled",
    );
    const [email] = await sentTo(request, account, candidate);
    expect(await sentTo(request, account, candidate)).toHaveLength(1);
    const sent = await intro(request, account, candidate);
    expect(sent.status).toBe("sent");
    expect(must(email).message_id).toBe(sent.id);

    await openAs(page, account, `/people?candidate=${candidate}`);
    await expect(personSheet(page).getByTestId("next-step")).toContainText(
        /^Follow-up to \S+ sends/,
    );

    // The follow-up's answer is lost the same way: still one email for it, on the intro's thread.
    const [followUp, first] = await waitForSent(request, account, candidate, 2, 60_000);
    await holds(
        () => sentTo(request, account, candidate),
        (rows) => rows.length === 2,
        Date.now() + 8_000,
        "two emails at Gmail",
    );
    expect(must(followUp).thread_id).toBe(must(first).thread_id);
    expect(must(followUp).in_reply_to).toContain(sent.id);
    expect(
        (await messagesOf(request, account, candidate)).filter((m) => m.status === "sent"),
    ).toHaveLength(2);
});

test("Gmail never answers the send: the intro is never sent twice", async ({ request }) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { gmail: "fake-gmail-timeout" });
    const [person] = await sourced(request, account, search.id);
    const candidate = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    const [decision] = await waitForDecisions(request, account, "message", 1, { candidate });
    await resolve(request, account, must(decision).id, "approve");

    // Past the grace period and two retries (five and ten seconds apart): at most one email, and
    // the intro isn't recorded as sent without Gmail's answer.
    await holds(
        () => sentTo(request, account, candidate),
        (rows) => rows.length <= 1,
        Date.now() + 25_000,
        "never two emails",
    );
    expect((await intro(request, account, candidate)).status).not.toBe("sent");
    expect((await sentTo(request, account, candidate)).length).toBeLessThanOrEqual(1);
});

test("Gmail disconnected while an intro waits for quiet hours: nothing goes, and it goes once after reconnecting", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, searchId, candidate, name } = await heldIntro(request);

    await openAs(page, account, "/settings");
    const gmail = page.getByRole("region", { name: "Gmail" });
    await gmail.getByRole("button", { name: "Disconnect" }).click();
    await gmail.getByRole("button", { name: "Disconnect" }).last().click();
    await expect(gmail.getByRole("status")).toHaveText(
        "Gmail is disconnected. Approved emails wait until you connect it again.",
    );

    // Quiet hours end while Gmail is gone: the intro stays approved, and says why.
    await endQuietHours(page);
    await holds(
        () => sentTo(request, account, candidate),
        (rows) => rows.length === 0,
        Date.now() + 8_000,
        "nothing sent while disconnected",
    );
    expect((await intro(request, account, candidate)).status).toBe("approved");
    await openAs(page, account, `/people?candidate=${candidate}`);
    const sheet = personSheet(page);
    await sheet.getByRole("button", { name: "Edit" }).click();
    await expect(draftCard(sheet, name).getByTestId("draft-status")).toContainText(
        "Connect Gmail in Settings to send this.",
    );

    await page.goto("/settings");
    await page
        .getByRole("region", { name: "Gmail" })
        .getByRole("button", { name: "Connect Gmail" })
        .click();
    await expect(
        page.getByRole("region", { name: "Gmail" }).getByTestId("gmail-status"),
    ).toHaveText(/^Connected/, { timeout: 15_000 });

    const [email] = await waitForSent(request, account, candidate, 1, 60_000);
    expect(must(email).sender).toBe(account.email);
    await waitForCandidate(
        request,
        account,
        searchId,
        candidate,
        (r) => r.stage === "contacted",
        30_000,
        "stage contacted",
    );
    await holds(
        () => sentTo(request, account, candidate),
        (rows) => rows.length === 1,
        Date.now() + 6_000,
        "one email at Gmail",
    );
});

test("a person added to Never contact while their intro waits gets nothing, and nothing about them is left to answer", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, searchId, candidate, name, personId } = await heldIntro(request);
    const address = must(
        (
            await ok(
                apiAs(request, account).GET("/api/people/{person_id}", {
                    params: { path: { person_id: personId } },
                }),
            )
        ).reach.email,
        "the person's address",
    );

    await openAs(page, account, "/rules");
    const card = page.getByRole("region", { name: "Never contact" });
    await card.getByLabel("Email address or LinkedIn profile URL").fill(address);
    await card.getByRole("button", { name: "Add to the list" }).click();
    await expect(card.getByRole("list", { name: "Never contact" })).toContainText(address);

    await endQuietHours(page);
    await waitForCandidate(
        request,
        account,
        searchId,
        candidate,
        finished,
        30_000,
        "their sequence stopped",
    );
    await holds(
        () => sentTo(request, account, candidate),
        (rows) => rows.length === 0,
        Date.now() + 8_000,
        "nothing sent",
    );
    expect((await intro(request, account, candidate)).status).toBe("cancelled");
    expect(
        (await openDecisions(request, account)).filter((d) => d.candidate_id === candidate),
    ).toHaveLength(0);

    // Needs you has nothing about them, and their sheet has nothing waiting on the recruiter.
    await page.goto("/needs");
    await expect(
        page
            .getByRole("progressbar", { name: "Cleared" })
            .or(page.getByText("Nothing needs you right now.")),
    ).toBeVisible();
    await expect(page.getByRole("main")).not.toContainText(name);
    await page.goto(`/people?candidate=${candidate}`);
    const sheet = personSheet(page);
    await expect(sheet.getByText("Cancelled")).toBeVisible();
    await expect(sheet.getByRole("region", { name: "Waiting on you" })).toHaveCount(0);

    // Back on Ground rules they're listed as added by the recruiter, with Remove.
    await page.goto("/rules");
    const list = page
        .getByRole("region", { name: "Never contact" })
        .getByRole("list", { name: "Never contact" });
    await expect(list.getByRole("listitem").filter({ hasText: address })).toBeVisible();
    await expect(page.getByRole("button", { name: `Remove ${address}` })).toBeVisible();
    const detail = await ok(
        apiAs(request, account).GET("/api/people/{person_id}", {
            params: { path: { person_id: personId } },
        }),
    );
    expect(detail.do_not_contact).toBe("by_you");
});
