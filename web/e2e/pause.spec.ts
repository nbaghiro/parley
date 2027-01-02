import type { APIRequestContext } from "@playwright/test";

import {
    expect,
    test,
    anotherContacted,
    candidateRow,
    closeSearchMenu,
    type Contacted,
    contactedCandidate,
    deliver,
    draftCard,
    openAs,
    sidebar,
    openDecisions,
    openSearchMenu,
    proposalCards,
    personSheet,
    readyRecruiter,
    resolve,
    searchOf,
    sourced,
    sentTo,
    waitForCandidate,
    waitForDecisions,
    waitForSent,
    expectStatus,
    finished,
    heldForLater,
    holds,
    messagesOf,
    newAccount,
    quietAroundNow,
    planCard,
    searchesOf,
    signedInAt,
} from "./helpers";
import { must } from "../src/test/helpers";

/* Pause works at three levels (one person, one search, everything) and holds the follow-up that
   was due; Resume picks up from the same point and the follow-up goes. Closing a search stops
   every sequence and proposes a closing note for people still in conversation. */

const SEQUENCE = [
    { day: 0, channel: "email" as const, label: "Intro" },
    { day: 2, channel: "email" as const, label: "Follow-up" },
];
const LATER_FOLLOW_UP = [
    { day: 0, channel: "email" as const, label: "Intro" },
    { day: 30, channel: "email" as const, label: "Follow-up" },
];
// Day 2 is twelve seconds after the intro under TIME_SCALE, and the follow-up's grace period
// four more; this is a little past both.
const PAST_THE_FOLLOW_UP = 18_000;

async function heldThenSent(request: APIRequestContext, c: Contacted, resume: () => Promise<void>) {
    await waitForCandidate(
        request,
        c.account,
        c.search.id,
        c.candidateId,
        (r) => r.next_step?.label === "Paused",
        30_000,
        "the sequence paused",
    );
    const intro = (await messagesOf(request, c.account, c.candidateId)).find(
        (m) => m.key === "step:0",
    );
    const due = Date.parse(must(intro?.sent_at, "the intro's send time")) + PAST_THE_FOLLOW_UP;
    await holds(
        () => sentTo(request, c.account, c.candidateId),
        (rows) => rows.length === 1,
        due,
        "only the intro sent",
    );
    await resume();
    await waitForSent(request, c.account, c.candidateId, 2, 30_000);
}

test("pausing one person holds their follow-up, and Resume sends it", async ({ page, request }) => {
    test.slow();
    const c = await contactedCandidate(request, { sequence: SEQUENCE });
    await openAs(page, c.account);
    await sidebar(page).getByRole("link", { name: "People", exact: true }).click();
    await page
        .getByRole("list", { name: "People" })
        .getByRole("button", { name: new RegExp(`^${c.name}`) })
        .click();
    const sheet = personSheet(page);
    await expect(sheet.getByRole("heading", { name: c.name, level: 2 })).toBeVisible();
    await sheet.getByRole("button", { name: "Pause" }).click();
    await expect(sheet.getByRole("status")).toHaveText(
        `Paused. Nothing goes to ${c.name} until you resume.`,
    );
    await expect(sheet.getByTestId("next-step")).toContainText(/^Paused\./);
    expect((await candidateRow(request, c.account, c.search.id, c.candidateId)).paused).toBe(true);

    await heldThenSent(request, c, async () => {
        await sheet.getByRole("button", { name: "Resume" }).click();
        await expect(sheet.getByRole("status")).toHaveText(
            `Resumed. ${c.name}'s next step runs on schedule.`,
        );
    });
});

test("pausing a search holds every send in it, and Resume carries on", async ({
    page,
    request,
}) => {
    test.slow();
    const c = await contactedCandidate(request, { sequence: SEQUENCE });
    await openAs(page, c.account);
    await sidebar(page).getByRole("link", { name: c.search.title }).click();
    await (await openSearchMenu(page)).getByRole("button", { name: "Pause" }).click();
    await expectStatus(page, /^Paused/);
    expect((await searchOf(request, c.account, c.search.id)).status).toBe("paused");

    await heldThenSent(request, c, async () => {
        await (await openSearchMenu(page)).getByRole("button", { name: "Resume" }).click();
        await expectStatus(page, /^Running/);
    });
});

test("pausing a search shows each of its people as paused, and Resume shows when the follow-up goes again", async ({
    page,
    request,
}) => {
    test.slow();
    const c = await contactedCandidate(request, { sequence: LATER_FOLLOW_UP });
    const first = c.name.split(" ")[0] ?? c.name;
    const row = () =>
        page
            .getByRole("list", { name: "People" })
            .getByRole("button", { name: new RegExp(`^${c.name}`) });
    await openAs(page, c.account);
    await sidebar(page).getByRole("link", { name: c.search.title }).click();
    await (await openSearchMenu(page)).getByRole("button", { name: "Pause" }).click();
    await expectStatus(page, /^Paused/);

    // The follow-up is 30 days out, so the workflow hasn't looked again: the row and the sheet
    // say Paused from the search alone.
    expect((await candidateRow(request, c.account, c.search.id, c.candidateId)).paused).toBe(true);
    await page.goto("/people");
    await expect(row().getByText(/^Paused(\. |$)/)).toBeVisible();
    await row().click();
    await expect(personSheet(page).getByTestId("next-step")).toContainText(/^Paused\./);

    await page.goto(`/searches/${c.search.id}`);
    await (await openSearchMenu(page)).getByRole("button", { name: "Resume" }).click();
    await expectStatus(page, /^Running/);
    await waitForCandidate(
        request,
        c.account,
        c.search.id,
        c.candidateId,
        (r) => !r.paused && r.next_step?.kind === "wait_reply",
        30_000,
        "the follow-up waiting again",
    );
    await page.goto("/people");
    await expect(row()).toContainText(`Waiting for ${first}'s reply until`);
    await expect(row().getByText(/^Paused/)).toHaveCount(0);
});

test("a paused search's plan card offers Resume, as the header menu does", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "started", "/");
    const [search] = await searchesOf(request, account);
    await page.goto(`/searches/${must(search).id}?view=plan`);
    const card = planCard(page, must(search).title);
    await expect(card.getByText("Running", { exact: true })).toBeVisible();
    await (await openSearchMenu(page)).getByRole("button", { name: "Pause" }).click();
    await expectStatus(page, /^Paused/);

    await expect(card).toContainText("Paused. Nothing sends until you resume it.");
    await expect(card.getByRole("button", { name: "Start search" })).toHaveCount(0);
    await card.getByRole("button", { name: "Resume" }).click();
    await expect(card.getByText("Running", { exact: true })).toBeVisible();
    await expectStatus(page, /^Running/);
    expect((await searchOf(request, account, must(search).id)).status).toBe("running");
});

test("Pause everything in Ground rules holds every send, and Resume everything carries on", async ({
    page,
    request,
}) => {
    test.slow();
    const c = await contactedCandidate(request, { sequence: SEQUENCE });
    await openAs(page, c.account);
    await sidebar(page).getByRole("link", { name: "Ground rules" }).click();
    const card = page.getByRole("region", { name: "Pause everything" });
    await card.getByRole("button", { name: "Pause everything" }).click();
    await expect(card.getByTestId("pause-state")).toHaveText(/^Everything is paused\./);

    await heldThenSent(request, c, async () => {
        await card.getByRole("button", { name: "Resume everything" }).click();
        await expect(card.getByTestId("pause-state")).toHaveText(
            /^Parley is working within these rules\./,
        );
    });
});

test("while everything is paused, the search, the sidebar, the person and Today say so, and Resume everything brings Running back", async ({
    page,
    request,
}) => {
    test.slow();
    const c = await contactedCandidate(request, { sequence: LATER_FOLLOW_UP });
    await openAs(page, c.account);
    await sidebar(page).getByRole("link", { name: "Ground rules" }).click();
    const card = page.getByRole("region", { name: "Pause everything" });
    await card.getByRole("button", { name: "Pause everything" }).click();
    await expect(card.getByTestId("pause-state")).toHaveText(/^Everything is paused\./);

    const searchLink = sidebar(page).getByRole("link", { name: c.search.title });
    await expect(searchLink).toContainText("Paused");
    await searchLink.click();
    await expectStatus(page, /^Paused · /);
    // The search's own Pause would change nothing, so the menu points to Ground rules instead.
    const menu = await openSearchMenu(page);
    await expect(menu.getByRole("button", { name: "Pause", exact: true })).toHaveCount(0);
    await expect(menu).toContainText("Everything is paused.");
    await expect(menu.getByRole("link", { name: "Resume it on Ground rules" })).toBeVisible();
    await closeSearchMenu(page);

    await page.goto("/people");
    // The workflow may have looked again since ("Paused"), or not yet ("Paused. Waiting…").
    await expect(
        page
            .getByRole("main")
            .getByRole("button", { name: c.name })
            .getByText(/^Paused(\. |$)/),
    ).toBeVisible();
    await page.goto(`/people?candidate=${c.candidateId}`);
    await expect(personSheet(page).getByTestId("next-step")).toHaveText(/^Paused\./);

    for (const path of ["/", "/needs"]) {
        await page.goto(path);
        const note = page.getByTestId("paused-note");
        await expect(note).toHaveText(
            "Everything is paused, so nothing sends. Resume it on Ground rules.",
        );
    }
    await page.getByTestId("paused-note").getByRole("link", { name: "Ground rules" }).click();
    await card.getByRole("button", { name: "Resume everything" }).click();
    await expect(card.getByTestId("pause-state")).toHaveText(
        /^Parley is working within these rules\./,
    );
    await expect(page.getByTestId("paused-note")).toHaveCount(0);
    await expect(searchLink).toContainText("Running");
    await searchLink.click();
    await expectStatus(page, /^Running · /);
});

test("closing a search stops its sequences and suggests a closing note for people in conversation", async ({
    page,
    request,
}) => {
    test.slow();
    const c = await contactedCandidate(request, { sequence: SEQUENCE });
    // A question waiting for the recruiter: the person is mid-conversation.
    await deliver(
        request,
        c.account,
        c.candidateId,
        "Could you tell me more about the on-call rotation?",
    );
    await waitForDecisions(request, c.account, "reply", 1, { candidate: c.candidateId });

    await openAs(page, c.account);
    await sidebar(page).getByRole("link", { name: c.search.title }).click();
    await (await openSearchMenu(page)).getByRole("button", { name: "Close" }).click();
    await page
        .getByRole("dialog", { name: "Close this search" })
        .getByRole("button", { name: "The role is filled" })
        .click();
    await expectStatus(page, /^Closed/);
    await expect(
        (await openSearchMenu(page)).getByText("Closed as filled. Every sequence has stopped.", {
            exact: false,
        }),
    ).toBeVisible();
    await closeSearchMenu(page);

    // The SearchWorkflow asks about a closing note, in Needs you and in the thread.
    const [proposal] = await waitForDecisions(request, c.account, "proposal", 1, {
        search: c.search.id,
    });
    expect(must(proposal).search_id).toBe(c.search.id);
    await expect(proposalCards(page).first()).toBeVisible({ timeout: 15_000 });
    await sidebar(page)
        .getByRole("link", { name: /^Needs you/ })
        .click();
    await page
        .getByRole("tablist", { name: "Kinds" })
        .getByRole("tab", { name: /^Suggestions/ })
        .click();
    const card = proposalCards(page).first();
    await expect(card).toBeVisible();
    await card.getByRole("button", { name: "Dismiss" }).click();
    await expect
        .poll(async () => (await openDecisions(request, c.account, { kind: "proposal" })).length)
        .toBe(0);

    // Nothing else goes to them.
    await waitForCandidate(
        request,
        c.account,
        c.search.id,
        c.candidateId,
        (r) => r.search_status === "closed" && finished(r),
        30_000,
        "the sequence stopped",
    );
    expect(await sentTo(request, c.account, c.candidateId)).toHaveLength(1);

    // Activity says why it closed in words, not the reason's code.
    await sidebar(page).getByRole("link", { name: "Activity", exact: true }).click();
    const closed = page
        .getByRole("main")
        .getByRole("listitem")
        .filter({
            hasText: `Closed ${c.search.title}`,
        });
    await expect(closed).toContainText(`The role is filled · ${c.search.title}`);
});

test("a search closed as cancelled says so in Activity", async ({ page, request }) => {
    const account = await newAccount(request, "drafting");
    const [search] = await searchesOf(request, account);
    const title = must(search).title;
    await openAs(page, account, `/searches/${must(search).id}`);
    await (await openSearchMenu(page)).getByRole("button", { name: "Close" }).click();
    await page
        .getByRole("dialog", { name: "Close this search" })
        .getByRole("button", { name: "The search is cancelled" })
        .click();
    await expectStatus(page, /^Closed/);
    await closeSearchMenu(page);

    await sidebar(page).getByRole("link", { name: "Activity", exact: true }).click();
    const closed = page
        .getByRole("main")
        .getByRole("listitem")
        .filter({
            hasText: `Closed ${title}`,
        });
    await expect(closed).toContainText(`The search was cancelled · ${title}`);
});

test("an intro approved while everything is paused says it's paused, not when it sends", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros" });
    const [person] = await sourced(request, account, search.id);
    const name = must(person).person_name;
    const candidateId = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    await waitForDecisions(request, account, "message", 1, { candidate: candidateId });

    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: "Ground rules" }).click();
    const pause = page.getByRole("region", { name: "Pause everything" });
    await pause.getByRole("button", { name: "Pause everything" }).click();
    await expect(pause.getByTestId("pause-state")).toHaveText(/^Everything is paused\./);

    await page.goto("/needs?tab=drafts");
    await draftCard(page, name).getByRole("button", { name: "Approve and send" }).click();
    await expect
        .poll(
            async () =>
                (await messagesOf(request, account, candidateId)).find((m) => m.key === "step:0")
                    ?.status,
        )
        .toBe("approved");
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        (r) => r.next_step?.label === "Paused",
        30_000,
        "the approved intro held by the pause",
    );
    await sidebar(page).getByRole("link", { name: "People", exact: true }).click();
    const row = page
        .getByRole("list", { name: "People" })
        .getByRole("button", { name: new RegExp(`^${name}`) });
    await expect(row).toContainText("Paused");
    await expect(row).not.toContainText("Nothing planned");
    await row.click();
    const sheet = personSheet(page);
    await expect(sheet.getByTestId("next-step")).toHaveText(/^Paused/);
    await expect(sheet.getByTestId("next-step")).not.toContainText("sends");
    const timeline = sheet.getByRole("list", { name: "Sent, received and scheduled" });
    await expect(timeline).toContainText("Approved, paused");
    await expect(timeline).not.toContainText("Sends");
    await sheet.getByRole("button", { name: "Edit" }).click();
    await expect(draftCard(sheet, name).getByTestId("draft-status")).toHaveText(
        "Approved. You paused everything, so nothing is sent. Cancel stops it.",
    );
    await holds(
        () => sentTo(request, account, candidateId),
        (rows) => rows.length === 0,
        Date.now() + 6_000,
        "nothing sent while paused",
    );
});

test("accepting the closing note sends it once to each person who replied, leaving out a person you paused and people who never wrote back", async ({
    page,
    request,
}) => {
    test.slow();
    // The follow-up is a month out (three minutes under TIME_SCALE), so the only email left to
    // go once the search closes is the closing note. With a day-2 follow-up it could go before
    // the close, while the others are set up.
    const c = await contactedCandidate(request, { sequence: LATER_FOLLOW_UP });
    const paused = await anotherContacted(request, c);
    const silent = await anotherContacted(request, c);
    for (const id of [c.candidateId, paused.candidateId]) {
        await deliver(request, c.account, id, "Could you tell me more about the on-call rotation?");
        await waitForDecisions(request, c.account, "reply", 1, { candidate: id });
    }

    await openAs(page, c.account, `/people?candidate=${paused.candidateId}`);
    const sheet = personSheet(page);
    await sheet.getByRole("button", { name: "Pause" }).click();
    await expect(sheet.getByRole("status")).toHaveText(
        `Paused. Nothing goes to ${paused.name} until you resume.`,
    );
    await page.keyboard.press("Escape");

    await sidebar(page).getByRole("link", { name: c.search.title }).click();
    await (await openSearchMenu(page)).getByRole("button", { name: "Close" }).click();
    await page
        .getByRole("dialog", { name: "Close this search" })
        .getByRole("button", { name: "The role is filled" })
        .click();
    await expectStatus(page, /^Closed/);
    await closeSearchMenu(page);
    await waitForDecisions(request, c.account, "proposal", 1, { search: c.search.id });

    await sidebar(page)
        .getByRole("link", { name: /^Needs you/ })
        .click();
    await page
        .getByRole("tablist", { name: "Kinds" })
        .getByRole("tab", { name: /^Suggestions/ })
        .click();
    // Before Accept, the suggestion names who the note goes to and shows what it says.
    const card = proposalCards(page).first();
    await expect(card).toContainText("1 person who replied is still in conversation.");
    const notes = card.getByRole("list", { name: "Closing notes" });
    await expect(notes.getByRole("listitem")).toHaveCount(1);
    await expect(notes.getByRole("listitem")).toContainText(`To ${c.name}`);
    await expect(notes.getByRole("listitem")).toContainText(
        `a quick note to let you know the ${c.search.title} role has been filled`,
    );
    await expect(notes).not.toContainText(paused.name);
    await expect(notes).not.toContainText(silent.name);
    await card.getByRole("button", { name: "Accept" }).click();
    await expect
        .poll(async () => (await openDecisions(request, c.account, { kind: "proposal" })).length)
        .toBe(0);

    const [note] = await waitForSent(request, c.account, c.candidateId, 2, 30_000);
    expect(must(note).text).toContain("has been filled");
    await holds(
        async () => [
            await sentTo(request, c.account, c.candidateId),
            await sentTo(request, c.account, paused.candidateId),
            await sentTo(request, c.account, silent.candidateId),
        ],
        ([mine, theirs, quiet]) =>
            mine?.length === 2 && theirs?.length === 1 && quiet?.length === 1,
        Date.now() + 6_000,
        "one closing note, and none to the paused or silent person",
    );
    for (const other of [paused, silent]) {
        expect(
            (await messagesOf(request, c.account, other.candidateId)).map((m) => m.key),
        ).not.toContain("closing");
    }
});

test("an intro a pause held goes as soon as you press Resume everything", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { quiet: quietAroundNow() });
    const [person] = await sourced(request, account, search.id);
    const candidateId = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    const [intro] = await waitForDecisions(request, account, "message", 1, {
        candidate: candidateId,
    });
    await resolve(request, account, must(intro).id, "approve");
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        heldForLater,
        30_000,
        "the intro held by quiet hours",
    );

    await openAs(page, account, "/rules");
    const pause = page.getByRole("region", { name: "Pause everything" });
    await pause.getByRole("button", { name: "Pause everything" }).click();
    await expect(pause.getByTestId("pause-state")).toHaveText(/^Everything is paused\./);
    // Ending quiet hours tries the send again, and now the pause holds it.
    await page.getByLabel("Don't send between").fill("00:00");
    await page.getByLabel("and", { exact: true }).fill("00:00");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(page.getByTestId("quiet-now")).toContainText("It isn't quiet hours now.");
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        (r) => r.next_step?.label === "Paused",
        30_000,
        "the intro held by the pause",
    );
    expect(await sentTo(request, account, candidateId)).toHaveLength(0);

    // Its grace period ran before it was held, so it doesn't wait for another.
    await pause.getByRole("button", { name: "Resume everything" }).click();
    await expect(pause.getByTestId("pause-state")).toHaveText(
        /^Parley is working within these rules\./,
    );
    await waitForSent(request, account, candidateId, 1, 15_000);
});

test("closing a search cancels an intro waiting for quiet hours, and the person sheet shows it", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { quiet: quietAroundNow() });
    const [person] = await sourced(request, account, search.id);
    const name = must(person).person_name;
    const candidateId = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    const [intro] = await waitForDecisions(request, account, "message", 1, {
        candidate: candidateId,
    });
    await resolve(request, account, must(intro).id, "approve");
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        heldForLater,
        30_000,
        "the intro held by quiet hours",
    );

    await openAs(page, account, `/searches/${search.id}`);
    await (await openSearchMenu(page)).getByRole("button", { name: "Close" }).click();
    await page
        .getByRole("dialog", { name: "Close this search" })
        .getByRole("button", { name: "The role is filled" })
        .click();
    await expectStatus(page, /^Closed/);
    await closeSearchMenu(page);

    await page.goto(`/people?candidate=${candidateId}`);
    const sheet = personSheet(page);
    await expect(sheet.getByRole("heading", { name, level: 2 })).toBeVisible();
    const timeline = sheet.getByRole("list", { name: "Sent, received and scheduled" });
    await expect(timeline).toContainText("Cancelled");
    await expect(timeline).not.toContainText("Sends");
    expect(
        (await messagesOf(request, account, candidateId)).find((m) => m.key === "step:0")?.status,
    ).toBe("cancelled");

    // Ending quiet hours sends nothing from the closed search.
    await page.goto("/rules");
    await page.getByLabel("Don't send between").fill("00:00");
    await page.getByLabel("and", { exact: true }).fill("00:00");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(page.getByTestId("quiet-now")).toContainText("It isn't quiet hours now.");
    await holds(
        () => sentTo(request, account, candidateId),
        (rows) => rows.length === 0,
        Date.now() + 6_000,
        "nothing sent from the closed search",
    );
});
