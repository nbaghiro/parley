import { expect, test } from "@playwright/test";

import {
  NO_QUIET,
  blocksOf,
  candidateSheet,
  changeRules,
  deliverReply,
  outreachTomas,
  readReply,
  recordedReply,
  reviewItems,
  send,
  thread,
  threadNotice,
  writerPosts,
  eventually,
  firstName,
  messagesOf,
  openAs,
  outboxOf,
  replyCard,
  replyData,
  replyWithAnswer,
  stageOf,
  needsRefs,
} from "./helpers";

/* The reply card (M5) against the real API, worker and fake Gmail: a candidate's reply, what
   Parley read in it and the answer it drafted, with send, edit, take over and not now. The
   active demo account has replies waiting (api/app/demo.py); the full loop delivers a new reply
   through the fake Gmail's mailbox and lets the worker's mail job record it. */

function firstLine(text: string): string {
  return text.split("\n").map((l) => l.trim()).find(Boolean) ?? text;
}

test("Send answer approves Parley's answer, and the worker sends it on the same thread", async ({ page, request }) => {
  const { account, reply } = await replyWithAnswer(request);
  await changeRules(request, account, (r) => ({ ...r, quiet_hours: NO_QUIET }));
  await openAs(page, account, `/candidates/${reply.candidate.id}`);

  const card = replyCard(page, reply.candidate.name);
  await expect(card).toHaveAttribute("data-need", "true");
  await expect(card.getByTestId("reply-answer")).toContainText(firstLine(reply.answer!.body));
  await card.getByRole("button", { name: "Send answer" }).click();
  await expect(card.getByTestId("reply-status")).toHaveText(/^(Approved\.|Answer sent)/);
  await expect(card).not.toHaveAttribute("data-need", "true");
  await expect(card.getByRole("button", { name: "Take over" })).toHaveCount(0);
  expect((await replyData(request, account, reply.message_id)).state).toBe("answered");

  // The worker sends it from Gmail, and it shows as a letter in the conversation.
  await eventually(
    () => outboxOf(request, account),
    (rows) => rows.some((r) => r.message_id === reply.answer!.message_id),
    20_000,
  );
  const letters = page.getByRole("list", { name: `Messages with ${reply.candidate.name}` });
  await expect(letters.getByText(firstLine(reply.answer!.body))).toBeVisible({ timeout: 15_000 });
});

test("E edits the answer from the keyboard and Ctrl+Enter saves it", async ({ page, request }) => {
  const { account, reply } = await replyWithAnswer(request);
  await openAs(page, account, `/candidates/${reply.candidate.id}`);
  const card = replyCard(page, reply.candidate.name);
  await expect(card).toBeVisible();

  await card.focus();
  await page.keyboard.press("e");
  const box = card.getByRole("textbox", { name: "Answer", exact: true });
  await expect(box).toBeFocused();
  // Escape cancels without saving.
  await box.fill("Not this one.");
  await box.press("Escape");
  await expect(card.getByRole("form", { name: "Edit answer" })).toHaveCount(0);
  await expect(card.getByTestId("reply-answer")).toContainText(firstLine(reply.answer!.body));

  await card.getByRole("button", { name: "Edit" }).click();
  await box.fill("   ");
  await card.getByRole("button", { name: "Save" }).click();
  await expect(card.getByRole("alert")).toHaveText("The answer is empty. Write something, or take over and reply yourself.");

  const edited = "Thanks for asking. I'll share the details on a short call. Does Thursday at 2pm work?";
  await box.fill(edited);
  await box.press("Control+Enter");
  await expect(card.getByRole("status")).toHaveText("Your changes are saved.");
  await expect(card.getByTestId("reply-answer")).toHaveText(edited);
  expect((await replyData(request, account, reply.message_id)).answer?.body).toBe(edited);

  await page.reload();
  await expect(replyCard(page, reply.candidate.name).getByTestId("reply-answer")).toHaveText(edited);
});

test("A sends the answer while the card has focus", async ({ page, request }) => {
  const { account, reply } = await replyWithAnswer(request);
  await openAs(page, account, `/candidates/${reply.candidate.id}`);
  const card = replyCard(page, reply.candidate.name);
  await expect(card.getByRole("button", { name: "Send answer" })).toBeVisible();
  await card.focus();
  await page.keyboard.press("a");
  await expect(card.getByTestId("reply-status")).toHaveText(/^(Approved\.|Answer sent)/);
  expect((await replyData(request, account, reply.message_id)).state).toBe("answered");
});

test("Take over asks first, then hands the person to the recruiter", async ({ page, request }) => {
  const { account, reply } = await replyWithAnswer(request);
  await openAs(page, account, `/candidates/${reply.candidate.id}`);
  const card = replyCard(page, reply.candidate.name);
  const first = firstName(reply.candidate.name);

  await card.getByRole("button", { name: "Take over" }).click();
  await expect(card.getByText(`Take over from Parley? It stops follow-ups and won't answer ${first} for you.`, { exact: false })).toBeVisible();
  await card.getByRole("button", { name: "Keep Parley on it" }).click();
  expect((await replyData(request, account, reply.message_id)).state).toBe("open");

  await card.getByRole("button", { name: "Take over" }).click();
  await card.getByRole("button", { name: "Take over" }).last().click();
  await expect(card.getByRole("status")).toHaveText(`${first} is handed to you.`);
  await expect(card.getByTestId("reply-status")).toHaveText(`You took over. Parley stopped follow-ups to ${first} and won't answer for you.`);
  expect(await stageOf(request, account, reply.candidate.id)).toBe("handed_off");
  expect((await replyData(request, account, reply.message_id)).state).toBe("taken_over");
});

test("Not now closes the reply without an answer and takes it off Needs you", async ({ page, request }) => {
  const { account, reply } = await replyWithAnswer(request);
  await openAs(page, account, `/candidates/${reply.candidate.id}`);
  const card = replyCard(page, reply.candidate.name);
  const first = firstName(reply.candidate.name);
  await card.getByRole("button", { name: "Not now" }).click();
  await expect(card.getByTestId("reply-status")).toHaveText(`Marked not now. Parley won't follow up with ${first}.`);
  await expect(card.getByRole("button")).toHaveCount(0);
  expect((await replyData(request, account, reply.message_id)).state).toBe("not_now");
  expect((await needsRefs(request, account)).some((r) => r.key === `reply:message:${reply.message_id}`)).toBe(false);
});

test("a failed action says so and leaves the reply as it was", async ({ page, request }) => {
  const { account, reply } = await replyWithAnswer(request);
  await openAs(page, account, `/candidates/${reply.candidate.id}`);
  const card = replyCard(page, reply.candidate.name);
  await expect(card).toBeVisible();
  await page.route("**/api/act", (route) => route.abort("connectionrefused"));
  await card.getByRole("button", { name: "Send answer" }).click();
  await expect(card.getByRole("alert")).toBeVisible();
  await expect(card.getByRole("button", { name: "Send answer" })).toBeEnabled();
  await page.unroute("**/api/act");
  expect((await replyData(request, account, reply.message_id)).state).toBe("open");
});

test("the reply card shows in the candidate sheet, which links to the whole conversation", async ({ page, request }) => {
  const { account, reply } = await replyWithAnswer(request);
  await openAs(page, account, `/needs?candidate=${reply.candidate.id}`);
  const sheet = candidateSheet(page);
  await expect(replyCard(page, reply.candidate.name).and(sheet.locator('[data-card="reply"]'))).toBeVisible();
  await sheet.getByRole("link", { name: "Open conversation" }).first().click();
  await expect(page).toHaveURL(new RegExp(`/candidates/${reply.candidate.id}$`));
  await expect(candidateSheet(page)).toHaveCount(0);
  await expect(page.getByRole("heading", { name: `Conversation with ${reply.candidate.name}` })).toBeAttached();
});

test("a reply that arrives in Gmail stops the follow-ups and waits on Needs you with Parley's answer", async ({ page, request }) => {
  // The outreach account wrote to Tomás two days ago, with a follow-up approved for later.
  const { account, search, tomas, followUp } = await outreachTomas(request);

  await deliverReply(request, account, tomas, "Thanks Casey. What does the on-call rotation look like on this team?");

  // The worker's mail job records it, stops the follow-up, and the Writer reads it.
  const reply = await recordedReply(request, account, tomas);
  // The follow-up approved for later won't go now.
  await eventually(
    () => messagesOf(request, account, tomas),
    (rows) => rows.find((m) => m.id === followUp.id)?.status !== "approved",
    20_000,
  );
  await eventually(
    () => needsRefs(request, account),
    (refs) => refs.some((r) => r.key === `reply:message:${reply.id}`),
    20_000,
  );
  expect(await stageOf(request, account, tomas)).not.toBe("contacted");

  await openAs(page, account, "/needs");
  const card = replyCard(page, "Tomás Alvarez");
  await expect(card).toBeVisible();
  await expect(card.getByTestId("reply-body")).toContainText("on-call rotation");
  await expect(card).toHaveAttribute("data-need", "true");
  await page.getByRole("tab", { name: /Replies/ }).click();
  await expect(card).toBeVisible();

  // The Writer also posts it in the search's conversation, with the reply card, and the card
  // works from there.
  await readReply(request, account, reply.id, true);
  await eventually(
    () => writerPosts(request, account, search.id),
    (posts) => posts.some((p) => p.cards.some((c) => c.ref === `message:${reply.id}`)),
  );
  await page.goto(`/searches/${search.id}`);
  await expect(thread(page).getByText("Tomás asked a question. Here's an answer to check before it goes.")).toBeVisible();
  const inThread = replyCard(page, "Tomás Alvarez").and(thread(page).locator('[data-card="reply"]'));
  await expect(inThread).toBeVisible();
  await inThread.getByRole("button", { name: "Not now" }).click();
  await expect(inThread.getByTestId("reply-status")).toHaveText("Marked not now. Parley won't follow up with Tomás.");
  expect((await replyData(request, account, reply.id)).state).toBe("not_now");
});

/* ---------- what the reply says ---------- */

const INTENTS = [
  {
    intent: "opt_out",
    body: "Please don't contact me again.",
    pill: "Opted out",
    summary: "Asks not to be contacted again.",
    stage: "declined",
    status: "Tomás asked not to be contacted again. Their address is on your never-contact list.",
  },
  {
    intent: "decline",
    body: "Not interested, thanks.",
    pill: "Not interested",
    summary: "Says they're not interested.",
    stage: "declined",
    status: "Parley won't follow up with Tomás.",
  },
  {
    intent: "not_now",
    body: "Not right now, maybe later this year.",
    pill: "Not now",
    summary: "Says now isn't a good time.",
    stage: "replied",
    answer: "Thanks for letting me know, Tomás. Would it be all right if I checked back in a few months?",
  },
  {
    intent: "interested",
    body: "Sounds great, happy to chat.",
    pill: "Interested",
    summary: "Says they're interested and open to a call.",
    stage: "interested",
    answer: "Thanks Tomás, glad to hear it. Would Tuesday or Wednesday afternoon work for a 20 minute call?",
  },
] as const;

for (const c of INTENTS) {
  test(`a reply read as ${c.intent} shows what it says and does what it means`, async ({ page, request }) => {
    const { account, tomas } = await outreachTomas(request);
    await deliverReply(request, account, tomas, c.body);
    const reply = await recordedReply(request, account, tomas);
    const data = await readReply(request, account, reply.id, "answer" in c);
    expect(data.intent).toBe(c.intent);
    expect(await stageOf(request, account, tomas)).toBe(c.stage);

    await openAs(page, account, `/candidates/${tomas}`);
    const card = replyCard(page, "Tomás Alvarez");
    await expect(card.locator("header")).toContainText(c.pill);
    await expect(card).toContainText(c.summary);
    if ("answer" in c) {
      await expect(card.getByTestId("reply-answer")).toContainText(c.answer);
      await expect(card.getByRole("button", { name: "Send answer" })).toBeEnabled();
      await expect(card).toHaveAttribute("data-need", "true");
    } else {
      // The conversation is closed: nothing to answer and no actions.
      expect(data.state).toBe("closed");
      expect(data.answer).toBeNull();
      await expect(card.getByTestId("reply-status")).toHaveText(c.status);
      await expect(card.getByRole("button")).toHaveCount(0);
      await expect(card).not.toHaveAttribute("data-need", "true");
      await expect(page.getByRole("complementary", { name: "Tomás Alvarez" })).toContainText("Declined");
      expect((await needsRefs(request, account)).some((r) => r.key === `reply:message:${reply.id}`)).toBe(false);
    }
    if (c.intent === "opt_out") {
      const blocked = (await blocksOf(request, account)).filter((b) => b.reason === "opt_out").map((b) => b.value);
      expect(blocked).toEqual(expect.arrayContaining(["tomas.alvarez@harbourbank.example", "https://www.linkedin.com/in/tomas-alvarez"]));
      await page.goto("/settings");
      await expect(page.getByRole("region", { name: "Never contact" }).getByRole("listitem").filter({ hasText: "tomas.alvarez@harbourbank.example" })).toContainText("Unsubscribed");
    }
  });
}

/* ---------- hand-off rules ---------- */

test("a reply that matches one of the recruiter's hand-off rules is handed to them with no answer drafted", async ({ page, request }) => {
  const { account, tomas } = await outreachTomas(request);
  // A rule of the recruiter's own, in Settings, that neither the defaults nor the brief have.
  await changeRules(request, account, (r) => ({ ...r, handoff: ["mentions another offer"] }));
  await deliverReply(request, account, tomas, "I have another offer on the table. How quickly could you move?");
  const reply = await recordedReply(request, account, tomas);
  const data = await readReply(request, account, reply.id, false);
  expect(data.handoff).toBe("mentions another offer");
  expect(data.answer).toBeNull();
  expect(await stageOf(request, account, tomas)).toBe("handed_off");

  await openAs(page, account, `/candidates/${tomas}`);
  const card = replyCard(page, "Tomás Alvarez");
  await expect(card.getByTestId("reply-status")).toHaveText("Handed to you because Tomás mentions another offer.");
  await expect(card.getByRole("button", { name: "Send answer" })).toHaveCount(0);
  await expect(card.getByTestId("reply-answer")).toHaveCount(0);

  // On Needs you, the person waits under Handed to you, and Mark done clears them.
  await eventually(
    () => needsRefs(request, account),
    (refs) => refs.some((r) => r.key === `person:candidate:${tomas}`),
  );
  await page.goto("/needs");
  await page.getByRole("tablist", { name: "Kinds" }).getByRole("tab", { name: /^Handed to you/ }).click();
  const item = page.locator(`[data-review-item="person:candidate:${tomas}"]`);
  await expect(reviewItems(page)).toHaveCount(1);
  const person = item.locator('[data-card="person"]');
  await expect(person).toHaveAttribute("aria-label", "Candidate: Tomás Alvarez");
  await expect(person).toContainText("Handed to you");
  await person.getByRole("button", { name: "Mark done" }).click();
  await expect(item).toHaveAttribute("data-cleared", "true");
  await expect(person.getByRole("status")).toHaveText("Marked done. Tomás Alvarez stays handed to you and is off Needs you.");
  await expect(person.getByRole("button", { name: "Mark done" })).toHaveCount(0);
  expect((await needsRefs(request, account)).some((r) => r.key === `person:candidate:${tomas}`)).toBe(false);
  expect(await stageOf(request, account, tomas)).toBe("handed_off");
});

test("a hand-off rule from the search's brief applies too", async ({ page, request }) => {
  const { account, tomas } = await outreachTomas(request);
  // No rules of the recruiter's own: the Payments brief hands off questions about pay.
  await changeRules(request, account, (r) => ({ ...r, handoff: [] }));
  await deliverReply(request, account, tomas, "What is the salary range?");
  const reply = await recordedReply(request, account, tomas);
  const data = await readReply(request, account, reply.id, false);
  expect(data.handoff).toBe("asks about pay");
  expect(await stageOf(request, account, tomas)).toBe("handed_off");

  await openAs(page, account, `/candidates/${tomas}`);
  await expect(replyCard(page, "Tomás Alvarez").getByTestId("reply-status")).toHaveText("Handed to you because Tomás asks about pay.");
});

/* ---------- when Parley can't read a reply ---------- */

test("a reply Parley can't read offers Write answer, and E writes the first answer", async ({ page, request }) => {
  const { account, tomas } = await outreachTomas(request);
  await deliverReply(request, account, tomas, "Simulate an error. Is the role remote?");
  const reply = await recordedReply(request, account, tomas);
  const data = await readReply(request, account, reply.id, false);
  expect(data.reading_failed).toBe(true);
  expect(data.intent).toBeNull();

  await openAs(page, account, `/candidates/${tomas}`);
  const card = replyCard(page, "Tomás Alvarez");
  await expect(card.getByTestId("reply-status")).toHaveText("Parley couldn't read this reply. Write an answer, or take over and reply to Tomás yourself.");
  await expect(card.getByRole("button", { name: "Send answer" })).toHaveCount(0);
  const write = card.getByRole("button", { name: "Write answer" });
  await expect(write).toHaveAttribute("title", "Write an answer (E)");
  await expect(card).toHaveAttribute("aria-keyshortcuts", "E");

  await card.focus();
  await page.keyboard.press("e");
  const box = card.getByRole("textbox", { name: "Answer", exact: true });
  await expect(box).toBeFocused();
  await expect(box).toHaveValue("");
  const text = "Hi Tomás, yes, the role is remote within Canada. Would a short call this week help?";
  await box.fill(text);
  await box.press("Control+Enter");
  await expect(card.getByRole("status")).toHaveText("Your changes are saved.");
  await expect(card.getByTestId("reply-answer")).toHaveText(text);
  await expect(card.getByRole("button", { name: "Send answer" })).toBeEnabled();
  await expect(card.getByRole("button", { name: "Edit" })).toBeVisible();
  const saved = await replyData(request, account, reply.id);
  expect(saved.answer?.body).toBe(text);
  expect(saved.answer?.status).toBe("draft");
});

test("Read again on the notice reads the reply once more and drafts the answer", async ({ page, request }) => {
  const { account, search, tomas } = await outreachTomas(request);
  await deliverReply(request, account, tomas, "Simulate an error once. Is the role remote?");
  const reply = await recordedReply(request, account, tomas);
  expect((await readReply(request, account, reply.id, false)).reading_failed).toBe(true);

  await openAs(page, account, `/searches/${search.id}`);
  const notice = threadNotice(page, "Parley couldn't read Tomás's reply. You can read it and answer yourself, or try again.");
  await expect(notice).toHaveAttribute("data-need", "true");
  await notice.getByRole("button", { name: "Read again" }).click();
  await expect(notice).toContainText("Resolved");

  // The worker reads it again on its next tick, and this time the Writer drafts an answer.
  const data = await readReply(request, account, reply.id, true);
  expect(data.intent).toBe("question");
  expect(data.reading_failed).toBe(false);
  await page.goto(`/candidates/${tomas}`);
  const card = replyCard(page, "Tomás Alvarez");
  await expect(card.getByTestId("reply-answer")).toContainText("Thanks for the question, Tomás.");
  await expect(card.getByRole("button", { name: "Send answer" })).toBeEnabled();
});

/* Asking in chat for a different answer (plan 7.3): the Planner finds the open reply and the
   Writer rewrites the same draft straight away, so the reply card in the thread shows the new
   version. Real API and FakeLLM; the Writer's shorter answer comes from api/app/agents/fake.py. */

test("asking in chat for a shorter answer has the Writer rewrite it on the reply card", async ({ page, request }) => {
  const { account, reply } = await replyWithAnswer(request);
  const searchId = String(reply.search_id);
  const first = firstName(reply.candidate.name);
  const before = reply.answer!;
  await openAs(page, account, `/searches/${searchId}`);
  await expect(thread(page)).toBeVisible({ timeout: 15_000 });

  await send(page, `Make the answer to ${first} shorter`);
  await expect(thread(page).getByText(`I've rewritten the answer to ${first}. It's on the card.`)).toBeVisible({ timeout: 15_000 });

  // The same draft, rewritten: still waiting for the recruiter, with nothing sent.
  const after = await replyData(request, account, reply.message_id);
  expect(after.state).toBe("open");
  expect(after.answer?.message_id).toBe(before.message_id);
  expect(after.answer?.status).toBe("draft");
  expect(after.answer?.body).not.toBe(before.body);
  expect(after.answer!.body.length).toBeLessThan(before.body.length);

  // The reply card joins Parley's message and shows the new answer, ready to send.
  const card = thread(page).locator('[data-card="reply"]').and(page.getByRole("region", { name: `${reply.candidate.name} replied`, exact: true })).last();
  await expect(card.getByTestId("reply-answer")).toContainText(firstLine(after.answer!.body));
  await expect(card.getByRole("button", { name: "Send answer" })).toBeEnabled();

  // It stays after a reload, and the candidate's conversation shows the same answer.
  await page.goto(`/candidates/${reply.candidate.id}`);
  await expect(replyCard(page, reply.candidate.name).getByTestId("reply-answer")).toContainText(firstLine(after.answer!.body));
});

test("an answer that's already approved isn't rewritten from chat", async ({ page, request }) => {
  const { account, reply } = await replyWithAnswer(request);
  const searchId = String(reply.search_id);
  const first = firstName(reply.candidate.name);
  await changeRules(request, account, (r) => ({ ...r, quiet_hours: NO_QUIET }));
  await openAs(page, account, `/candidates/${reply.candidate.id}`);
  const card = replyCard(page, reply.candidate.name);
  await card.getByRole("button", { name: "Send answer" }).click();
  await expect(card.getByTestId("reply-status")).toHaveText(/^(Approved\.|Answer sent)/);
  const approved = await replyData(request, account, reply.message_id);

  await page.goto(`/searches/${searchId}`);
  await expect(thread(page)).toBeVisible({ timeout: 15_000 });
  await send(page, `Make the answer to ${first} shorter`);
  // Approved, so it's no longer waiting on anyone. Other replies in the search may still be,
  // so Parley either asks whose answer to rewrite or says there's none.
  await expect(
    thread(page).getByText(/^(Whose answer should I rewrite\? Tell me their name\.|There's no reply in this search waiting for an answer\.)$/),
  ).toBeVisible({ timeout: 15_000 });
  const after = await replyData(request, account, reply.message_id);
  expect(after.answer?.body).toBe(approved.answer?.body);
  expect(after.state).toBe("answered");
});
