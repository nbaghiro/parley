import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import {
  candidateRow,
  contactedCandidate,
  deliver,
  openAs,
  openDecisions,
  personSheet,
  proposalCards,
  searchOf,
  sentTo,
  waitForCandidate,
  waitForDecisions,
  waitForSent,
  type Contacted,
} from "./helpers";

/* Pause works at three levels (one person, one search, everything) and holds the follow-up that
   was due; Resume picks up from the same point and the follow-up goes. Closing a search stops
   every sequence and proposes a closing note for people still in conversation. */

// The follow-up goes on day 2, twelve seconds after the intro under TIME_SCALE.
const SEQUENCE = [
  { day: 0, channel: "email" as const, label: "Intro" },
  { day: 2, channel: "email" as const, label: "Follow-up" },
];
const PAST_THE_FOLLOW_UP = 18_000;

async function heldThenSent(page: Page, request: APIRequestContext, c: Contacted, resume: () => Promise<void>) {
  await page.waitForTimeout(PAST_THE_FOLLOW_UP);
  expect(await sentTo(request, c.account, c.candidateId)).toHaveLength(1);
  await resume();
  await waitForSent(request, c.account, c.candidateId, 2, 30_000);
}

test("pausing one person holds their follow-up, and Resume sends it", async ({ page, request }) => {
  test.slow();
  const c = await contactedCandidate(request, { sequence: SEQUENCE });
  await openAs(page, c.account, `/people?candidate=${c.candidateId}`);
  const sheet = personSheet(page);
  await sheet.getByRole("button", { name: "Pause" }).click();
  await expect(sheet.getByRole("status")).toHaveText(`Paused. Nothing goes to ${c.name} until you resume.`);
  await expect(sheet.getByTestId("next-step")).toContainText(/^Paused\./);
  expect((await candidateRow(request, c.account, c.search.id, c.candidateId)).paused).toBe(true);

  await heldThenSent(page, request, c, async () => {
    await sheet.getByRole("button", { name: "Resume" }).click();
    await expect(sheet.getByRole("status")).toHaveText(`Resumed. ${c.name}'s next step runs on schedule.`);
  });
});

test("pausing a search holds every send in it, and Resume carries on", async ({ page, request }) => {
  test.slow();
  const c = await contactedCandidate(request, { sequence: SEQUENCE });
  await openAs(page, c.account, `/searches/${c.search.id}`);
  await page.getByTestId("search-header").getByRole("button", { name: "Pause" }).click();
  await expect(page.getByTestId("status-line")).toHaveText(/^Paused/);
  expect((await searchOf(request, c.account, c.search.id)).status).toBe("paused");

  await heldThenSent(page, request, c, async () => {
    await page.getByTestId("search-header").getByRole("button", { name: "Resume" }).click();
    await expect(page.getByTestId("status-line")).toHaveText(/^Running/);
  });
});

test("Pause everything in Ground rules holds every send, and Resume everything carries on", async ({ page, request }) => {
  test.slow();
  const c = await contactedCandidate(request, { sequence: SEQUENCE });
  await openAs(page, c.account, "/rules");
  const card = page.getByRole("region", { name: "Pause everything" });
  await card.getByRole("button", { name: "Pause everything" }).click();
  await expect(card.getByTestId("pause-state")).toHaveText(/^Everything is paused\./);

  await heldThenSent(page, request, c, async () => {
    await card.getByRole("button", { name: "Resume everything" }).click();
    await expect(card.getByTestId("pause-state")).toHaveText(/^Parley is working within these rules\./);
  });
});

test("closing a search stops its sequences and suggests a closing note for people in conversation", async ({ page, request }) => {
  test.slow();
  const c = await contactedCandidate(request, { sequence: SEQUENCE });
  // A question waiting for the recruiter: the person is mid-conversation.
  await deliver(request, c.account, c.candidateId, "Could you tell me more about the on-call rotation?");
  await waitForDecisions(request, c.account, "reply", 1, { candidate: c.candidateId });

  await openAs(page, c.account, `/searches/${c.search.id}`);
  await page.getByTestId("search-header").getByRole("button", { name: "Close" }).click();
  await page.getByRole("dialog", { name: "Close this search" }).getByRole("button", { name: "The role is filled" }).click();
  await expect(page.getByTestId("status-line")).toHaveText(/^Closed/);
  await expect(page.getByText("Closed as filled. Every sequence has stopped.", { exact: false })).toBeVisible();

  // The SearchWorkflow asks about a closing note, in Needs you and in the thread.
  const [proposal] = await waitForDecisions(request, c.account, "proposal", 1, { search: c.search.id });
  expect(proposal!.search_id).toBe(c.search.id);
  await expect(proposalCards(page).first()).toBeVisible({ timeout: 15_000 });
  await page.goto("/needs?tab=proposals");
  const card = proposalCards(page).first();
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Dismiss" }).click();
  await expect.poll(async () => (await openDecisions(request, c.account, { kind: "proposal" })).length).toBe(0);

  // Nothing else goes to them, and the reply decision was withdrawn with the search.
  await page.waitForTimeout(PAST_THE_FOLLOW_UP);
  expect(await sentTo(request, c.account, c.candidateId)).toHaveLength(1);
  await waitForCandidate(request, c.account, c.search.id, c.candidateId, (r) => r.search_status === "closed");
});
