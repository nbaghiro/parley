import { expect, test } from "@playwright/test";

import {
  INTRO_AND_FOLLOW_UP,
  activityOf,
  apiGet,
  candidateRow,
  contactedCandidate,
  deliver,
  eventually,
  messagesOf,
  openAs,
  openDecisions,
  parleyTurns,
  personCard,
  personSheet,
  replyCard,
  sentTo,
  turnsOf,
  waitForCandidate,
  waitForDecisions,
  waitForSent,
} from "./helpers";

/* Replies, through the whole stack: the fake Gmail delivers the person's reply, the mailbox is
   read, the CandidateWorkflow has the Writer classify it (FakeLLM reads plain phrases) and acts
   under "Approve intros" with the default answers (not now, questions, opt-outs):

   - a question the brief answers is answered alone; any other question waits as a reply
     decision with the drafted answer;
   - "not now" is answered alone and a check-in is scheduled;
   - an opt-out puts the person on the never-contact list;
   - interest becomes a hand-off: a Needs you card, an update in the search's thread and an
     email to the recruiter;
   - a decline ends the sequence;
   - an out-of-office answer is dropped, so the follow-ups carry on;
   - after any reply, the follow-ups never go. */

type NeverContact = { person_id: string; reason: string };

test("a question the brief answers is answered alone, and the follow-ups stop", async ({ page, request }) => {
  test.slow();
  const { account, search, candidateId, name } = await contactedCandidate(request);
  await deliver(request, account, candidateId, "Thanks for writing. Where is the role based?");

  const [answer] = await waitForSent(request, account, candidateId, 2);
  expect(answer!.text).toContain("role is based in");
  expect((await openDecisions(request, account)).filter((d) => d.candidate_id === candidateId)).toHaveLength(0);
  const row = await waitForCandidate(request, account, search.id, candidateId, (r) => r.stage === "replied");
  expect(row.stage).toBe("replied");

  // The sheet's timeline has the reply and the answer.
  await openAs(page, account, `/people?candidate=${candidateId}`);
  const timeline = personSheet(page).getByRole("list", { name: "Sent, received and scheduled" });
  await expect(timeline.getByRole("listitem")).toHaveCount(3);
  await timeline.getByRole("button", { name: /Replied/ }).click();
  await expect(timeline).toContainText("Where is the role based?");
  await timeline.getByRole("button", { name: /Sent/ }).last().click();
  await expect(timeline).toContainText("role is based in");
  await expect(personSheet(page).getByRole("heading", { name, level: 2 })).toBeVisible();
});

test("any other question waits as a reply decision; Send answer sends it", async ({ page, request }) => {
  test.slow();
  const { account, candidateId, name } = await contactedCandidate(request);
  await deliver(request, account, candidateId, "What does the on-call rotation look like on this team?");
  await waitForDecisions(request, account, "reply", 1, { candidate: candidateId });
  expect(await sentTo(request, account, candidateId)).toHaveLength(1);

  await openAs(page, account, "/needs?tab=replies");
  const card = replyCard(page, name);
  await expect(card).toBeVisible();
  await expect(card).toContainText("on-call rotation");
  await expect(card.getByRole("group", { name: "Parley's answer" })).toContainText("I'll find out the details");
  await card.getByRole("button", { name: "Send answer" }).click();
  const [answer] = await waitForSent(request, account, candidateId, 2);
  expect(answer!.text).toContain("I'll find out the details");
  await expect.poll(async () => (await openDecisions(request, account, { kind: "reply" })).length).toBe(0);
});

test("not now is answered alone and a check-in is scheduled", async ({ page, request }) => {
  test.slow();
  const { account, search, candidateId } = await contactedCandidate(request);
  await deliver(request, account, candidateId, "Not right now, I'm in the middle of a launch. Maybe in a few months.");

  const [answer] = await waitForSent(request, account, candidateId, 2);
  expect(answer!.text).toContain("checked back in a few months");
  const row = await waitForCandidate(request, account, search.id, candidateId, (r) => r.next_step?.kind === "check_in", 30_000, "a check-in");
  expect(row.next_step_line).not.toBe("");

  await openAs(page, account, `/people?candidate=${candidateId}`);
  await expect(personSheet(page).getByTestId("next-step")).toContainText(row.next_step_line);
});

test("an opt-out puts the person on the never-contact list, confirms it once, and nothing more goes to them", async ({ page, request }) => {
  test.slow();
  const { account, search, candidateId, personId, name } = await contactedCandidate(request);
  await deliver(request, account, candidateId, "Please stop emailing me.");

  await eventually(() => apiGet<NeverContact[]>(request, account, "/api/never-contact"), (list) => list.some((n) => n.person_id === personId), 30_000, "the opt-out recorded");
  const list = await apiGet<NeverContact[]>(request, account, "/api/never-contact");
  expect(list.find((n) => n.person_id === personId)?.reason).toBe("opted_out");
  expect((await candidateRow(request, account, search.id, candidateId)).do_not_contact).toBe("opted_out");
  // The rules answer opt-outs alone, so one short confirmation goes, and nothing after it.
  const [confirmation] = await waitForSent(request, account, candidateId, 2, 30_000);
  expect(confirmation!.text).toContain("won't contact you again");
  await page.waitForTimeout(8_000);
  expect(await sentTo(request, account, candidateId)).toHaveLength(2);

  await openAs(page, account, "/rules");
  const never = page.getByRole("region", { name: "Never contact" });
  await expect(never).toContainText(name);
  await openAs(page, account, `/people?candidate=${candidateId}`);
  await expect(personSheet(page).getByTestId("next-step")).toContainText("Unsubscribed. Parley won't contact them again.");
});

test("interest becomes a hand-off: Needs you, an update in the thread, an email to the recruiter, then Mark handled", async ({ page, request }) => {
  test.slow();
  const { account, search, candidateId, name } = await contactedCandidate(request);
  await deliver(request, account, candidateId, "Sounds good, I'd be happy to talk. I'm interested.");

  const [handoff] = await waitForDecisions(request, account, "handoff", 1, { candidate: candidateId });
  expect(handoff!.text).toContain(name);
  await eventually(() => turnsOf(request, account, search.id), (turns) => turns.some((t) => t.kind === "update" && t.cards.some((c) => c.type === "person")), 20_000, "the hand-off posted");
  await eventually(() => activityOf(request, account), (rows) => rows.some((r) => r.verb === "recruiter.emailed"), 20_000, "the recruiter emailed");

  // In the search's thread, as an update with the person's card.
  await openAs(page, account, `/searches/${search.id}`);
  const update = parleyTurns(page, "update").filter({ has: personCard(page, name) });
  await expect(update.first()).toBeVisible();

  // On Needs you, first, under Handed to you.
  await page.goto("/needs");
  await page.getByRole("tab", { name: /^Handed to you/ }).click();
  const card = personCard(page, name);
  await expect(card).toContainText("Handed to you");
  await card.getByRole("button", { name: "Mark handled" }).click();
  await expect(card.getByRole("status")).toHaveText(`Marked handled. ${name} is off Needs you.`);
  await expect.poll(async () => (await candidateRow(request, account, search.id, candidateId)).stage).toBe("handed_off");
  expect((await openDecisions(request, account, { kind: "handoff" })).length).toBe(0);
});

test("a decline ends the sequence with nothing more sent, and the person sheet says Declined", async ({ page, request }) => {
  test.slow();
  const { account, search, candidateId, name } = await contactedCandidate(request, { sequence: INTRO_AND_FOLLOW_UP });
  await deliver(request, account, candidateId, "Not interested, thanks. I'm happy where I am.");
  await waitForCandidate(request, account, search.id, candidateId, (r) => r.stage === "declined", 30_000, "declined");
  const inbound = (await messagesOf(request, account, candidateId)).filter((m) => m.direction === "in");
  expect(inbound[0]?.intent).toBe("decline");
  expect((await openDecisions(request, account)).filter((d) => d.candidate_id === candidateId)).toHaveLength(0);

  // What the recruiter sees: the reply on the sheet's timeline, the stage, and nothing planned.
  await openAs(page, account, `/people?candidate=${candidateId}`);
  const sheet = personSheet(page);
  await expect(sheet.getByRole("heading", { name, level: 2 })).toBeVisible();
  await expect(sheet).toContainText("Declined");
  const timeline = sheet.getByRole("list", { name: "Sent, received and scheduled" });
  await timeline.getByRole("button", { name: /Replied/ }).click();
  await expect(timeline).toContainText("happy where I am");
  await expect(sheet.getByRole("button", { name: "Send now" })).toHaveCount(0);

  // The follow-up's day (18 seconds after the intro) passes and nothing more goes.
  await page.waitForTimeout(24_000);
  expect(await sentTo(request, account, candidateId)).toHaveLength(1);
  await page.goto("/people?stage=declined");
  await expect(page.getByRole("list", { name: "People" })).toContainText(name);
});

test("an out-of-office answer isn't a reply: the stage stays, nothing waits on the recruiter, and the follow-up still goes", async ({ page, request }) => {
  test.slow();
  const { account, search, candidateId } = await contactedCandidate(request, { sequence: INTRO_AND_FOLLOW_UP });
  await deliver(request, account, candidateId, "I'm out of the office until Monday with limited access to email.", "auto_reply");

  // The follow-up goes on its day as if nothing had arrived.
  const [followUp] = await waitForSent(request, account, candidateId, 2, 45_000);
  expect(followUp!.text).not.toContain("out of the office");
  const row = await candidateRow(request, account, search.id, candidateId);
  expect(row.stage).toBe("contacted");
  expect((await messagesOf(request, account, candidateId)).filter((m) => m.direction === "in")).toHaveLength(0);
  expect((await openDecisions(request, account)).filter((d) => d.candidate_id === candidateId)).toHaveLength(0);

  // The sheet shows the two emails and no reply.
  await openAs(page, account, `/people?candidate=${candidateId}`);
  const timeline = personSheet(page).getByRole("list", { name: "Sent, received and scheduled" });
  await expect(timeline.getByRole("button", { name: /Sent/ })).toHaveCount(2);
  await expect(timeline.getByRole("button", { name: /Replied/ })).toHaveCount(0);
  await page.goto("/needs?tab=replies");
  await expect(page.getByRole("main")).not.toContainText("out of the office");
});

test("after a reply the follow-up never goes, even once its day has passed", async ({ page, request }) => {
  test.slow();
  const { account, search, candidateId } = await contactedCandidate(request, { sequence: INTRO_AND_FOLLOW_UP });
  const intro = (await messagesOf(request, account, candidateId)).find((m) => m.key === "step:0");
  await deliver(request, account, candidateId, "Thanks for writing. Where is the role based?");
  await waitForSent(request, account, candidateId, 2);

  // Day 3 is 18 seconds after the intro under TIME_SCALE; wait well past it.
  const due = new Date(intro!.sent_at!).getTime() + 18_000;
  await page.waitForTimeout(Math.max(0, due - Date.now()) + 10_000);
  const sent = await sentTo(request, account, candidateId);
  expect(sent).toHaveLength(2);
  expect(sent[0]!.text).toContain("role is based in");
  expect((await messagesOf(request, account, candidateId)).find((m) => m.key === "step:1")?.status ?? "none").not.toBe("sent");
  const row = await candidateRow(request, account, search.id, candidateId);
  expect(row.next_step?.kind ?? "none").not.toBe("send");

  await openAs(page, account, `/people?candidate=${candidateId}`);
  await expect(personSheet(page).getByTestId("next-step")).not.toContainText(/Follow-up to \S+ sends/);
});
