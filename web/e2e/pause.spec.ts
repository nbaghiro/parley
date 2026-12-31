import type { APIRequestContext } from "@playwright/test";

import {
    expect,
    test,
    candidateRow,
    closeSearchMenu,
    type Contacted,
    contactedCandidate,
    deliver,
    openAs,
    sidebar,
    openDecisions,
    openSearchMenu,
    proposalCards,
    personSheet,
    searchOf,
    sentTo,
    waitForCandidate,
    waitForDecisions,
    waitForSent,
    expectStatus,
    finished,
    holds,
    messagesOf,
} from "./helpers";
import { must } from "../src/test/must";

/* Pause works at three levels (one person, one search, everything) and holds the follow-up that
   was due; Resume picks up from the same point and the follow-up goes. Closing a search stops
   every sequence and proposes a closing note for people still in conversation. */

const SEQUENCE = [
    { day: 0, channel: "email" as const, label: "Intro" },
    { day: 2, channel: "email" as const, label: "Follow-up" },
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
});
