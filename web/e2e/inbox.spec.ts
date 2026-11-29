import { expect, test } from "@playwright/test";

import {
  apiGet,
  blocksOf,
  deliverToInbox,
  draftCard,
  eventually,
  messagesOf,
  needsRefs,
  openAs,
  outreachTomas,
  readReply,
  recordedReply,
  replyCard,
  replyData,
  stageOf,
  threadNotice,
} from "./helpers";

/* The mail job (M5) against the real API, worker and fake Gmail: everything that can arrive in
   the recruiter's mailbox besides a plain reply. A bounce or a complaint blocks the address,
   declines the person and fails what was still waiting; an out-of-office answer and mail that
   has nothing to do with a candidate change nothing; a reply from someone other than the
   candidate waits for the recruiter instead of being acted on; and a message is recorded once
   however often the mailbox is read. Each spec uses a fresh outreach account, where Tomás was
   written to two days ago and has a follow-up approved for later (api/app/demo.py). */

const TOMAS = "Tomás Alvarez";
const TOMAS_EMAIL = "tomas.alvarez@harbourbank.example";

type LogPage = { entries: { verb: string; data: Record<string, unknown> }[] };

for (const kind of ["bounce", "complaint"] as const) {
  test(`a ${kind} declines the person, fails the follow-up and adds the address to Never contact`, async ({ page, request }) => {
    const { account, search, tomas, followUp } = await outreachTomas(request);

    // The mail job reads it straight away (or the worker does, a moment before).
    const delivered = await deliverToInbox(request, account, kind, tomas);
    expect(delivered.replies).toEqual([]);
    await eventually(
      () => stageOf(request, account, tomas),
      (stage) => stage === "declined",
    );
    const waiting = (await messagesOf(request, account, tomas)).find((m) => m.id === followUp.id);
    expect(waiting?.status).toBe("failed");
    expect((await blocksOf(request, account)).map((b) => [b.value, b.reason])).toContainEqual([TOMAS_EMAIL, kind]);

    // The search's conversation says what happened.
    await openAs(page, account, `/searches/${search.id}`);
    const line =
      kind === "bounce"
        ? `The email to Tomás at ${TOMAS_EMAIL} bounced, so Parley stopped writing to them and added the address to your never-contact list.`
        : "Tomás marked your email as spam, so Parley stopped writing to them and added the address to your never-contact list.";
    await expect(threadNotice(page, line)).toBeVisible();

    // The conversation shows the declined stage and the follow-up that won't go.
    await page.goto(`/candidates/${tomas}`);
    const panel = page.getByRole("complementary", { name: TOMAS });
    await expect(panel).toContainText("Declined");
    const draft = draftCard(page, TOMAS);
    await expect(draft.first()).toHaveAttribute("data-status", "failed");
    const what = kind === "bounce" ? "bounced" : "was reported as spam";
    await expect(draft.first().getByTestId("draft-status")).toHaveText(`Email to ${TOMAS_EMAIL} ${what}, so nothing more goes to them.`);

    // Ground rules lists the address, and it stays on the list.
    await page.goto("/rules");
    const row = page.getByRole("region", { name: "Never contact" }).getByRole("listitem").filter({ hasText: TOMAS_EMAIL });
    await expect(row).toContainText(kind === "bounce" ? "Bounced" : "Marked as spam");
    await expect(row.getByText("Stays on the list")).toBeVisible();

    // The same report again changes nothing more.
    const again = await deliverToInbox(request, account, kind, tomas);
    expect(again.bounces).toBe(0);
    await new Promise((r) => setTimeout(r, 2000));
    expect((await blocksOf(request, account)).filter((b) => b.value === TOMAS_EMAIL)).toHaveLength(1);
    await page.goto(`/searches/${search.id}`);
    await expect(threadNotice(page, line)).toHaveCount(1);
  });
}

test("an out-of-office answer isn't a reply: follow-ups keep going and nothing waits on the recruiter", async ({ page, request }) => {
  const { account, tomas, followUp } = await outreachTomas(request);
  const before = (await needsRefs(request, account)).length;

  const delivered = await deliverToInbox(request, account, "auto_reply", tomas);
  expect(delivered.replies).toEqual([]);
  // The mail job logs it on the candidate and moves on.
  await eventually(
    () => apiGet<LogPage>(request, account, `/api/log?subject=${encodeURIComponent(`candidate:${tomas}`)}`),
    (log) => log.entries.some((e) => e.verb === "mail.auto_reply"),
  );
  // A few worker ticks later nothing else has happened.
  await new Promise((r) => setTimeout(r, 2500));
  const messages = await messagesOf(request, account, tomas);
  expect(messages.filter((m) => m.speaker === "candidate")).toEqual([]);
  expect(messages.find((m) => m.id === followUp.id)?.status).toBe("approved");
  expect(await stageOf(request, account, tomas)).toBe("contacted");
  const refs = await needsRefs(request, account);
  expect(refs.filter((r) => r.type === "reply")).toEqual([]);
  expect(refs.length).toBe(before);

  await openAs(page, account, `/candidates/${tomas}`);
  const letters = page.getByRole("list", { name: `Messages with ${TOMAS}` });
  await expect(letters).toBeVisible();
  await expect(letters.locator('[data-letter="them"]')).toHaveCount(0);
  await expect(page.locator('[data-card="reply"]')).toHaveCount(0);
  await expect(page.getByText("I'm out of the office until Monday.")).toHaveCount(0);
});

test("mail that has nothing to do with a candidate is left alone", async ({ request }) => {
  const { account, tomas, followUp } = await outreachTomas(request);
  const before = await messagesOf(request, account, tomas);
  const delivered = await deliverToInbox(request, account, "unrelated", tomas);
  expect(delivered.replies).toEqual([]);
  expect(delivered.bounces).toBe(0);
  await new Promise((r) => setTimeout(r, 2500));
  const after = await messagesOf(request, account, tomas);
  expect(after.map((m) => [m.id, m.status])).toEqual(before.map((m) => [m.id, m.status]));
  expect(after.find((m) => m.id === followUp.id)?.status).toBe("approved");
  expect(await stageOf(request, account, tomas)).toBe("contacted");
  expect(await blocksOf(request, account)).toEqual([]);
});

test("a reply is recorded once, however often the mailbox is read", async ({ page, request }) => {
  const { account, tomas } = await outreachTomas(request);
  await deliverToInbox(request, account, "reply", tomas, { body: "Is the role remote?" });
  const reply = await recordedReply(request, account, tomas);
  // The mail job then loses its place (Gmail no longer has history that old) and catches up:
  // it lists the last week of mail on Parley's threads again, the reply included.
  const again = await deliverToInbox(request, account, "unrelated", tomas, { catch_up: true });
  expect(again.caught_up).toBe(true);
  expect(again.seen).toBeGreaterThanOrEqual(1);
  expect(again.replies).toEqual([]);
  // And the worker keeps reading the mailbox every second.
  await new Promise((r) => setTimeout(r, 2500));
  const replies = (await messagesOf(request, account, tomas)).filter((m) => m.speaker === "candidate");
  expect(replies.map((m) => m.id)).toEqual([reply.id]);
  const log = await apiGet<LogPage>(request, account, `/api/log?subject=${encodeURIComponent(`message:${reply.id}`)}`);
  expect(log.entries.filter((e) => e.verb === "reply.received")).toHaveLength(1);

  // The conversation shows it once, with one reply card.
  await openAs(page, account, `/candidates/${tomas}`);
  const letters = page.getByRole("list", { name: `Messages with ${TOMAS}` });
  await expect(letters.locator('[data-letter="them"]')).toHaveCount(1);
  await expect(page.locator('[data-card="reply"]')).toHaveCount(1);
});

test("a reply from someone else on the thread waits for the recruiter rather than being acted on", async ({ page, request }) => {
  const { account, tomas } = await outreachTomas(request);
  const colleague = "sam.reid@harbourbank.example";
  await deliverToInbox(request, account, "reply", tomas, { body: "Please remove me from your list, I'm not the right person.", sender: colleague });
  const reply = await recordedReply(request, account, tomas);
  const data = await readReply(request, account, reply.id, false);
  // What it says is read, but Tomás isn't blocked or declined, and no answer is drafted.
  expect(data.intent).toBe("opt_out");
  expect(data.state).toBe("open");
  expect(data.other_sender).toBe(colleague);
  expect(data.answer).toBeNull();
  expect(await stageOf(request, account, tomas)).toBe("replied");
  expect(await blocksOf(request, account)).toEqual([]);
  await eventually(
    () => needsRefs(request, account),
    (refs) => refs.some((r) => r.key === `reply:message:${reply.id}`),
  );

  await openAs(page, account, "/needs");
  const card = replyCard(page, TOMAS);
  await expect(card).toHaveAttribute("data-need", "true");
  await expect(card.getByTestId("reply-sender")).toHaveText(`from ${colleague}`);
  await expect(card.getByTestId("reply-status")).toHaveText(`This came from ${colleague}, not Tomás, so Parley didn't act on it. Write an answer, or take over.`);
  await expect(card.getByRole("button", { name: "Send answer" })).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Write answer" })).toBeVisible();
  await expect(card.getByRole("button", { name: "Not now" })).toBeVisible();
  expect((await replyData(request, account, reply.id)).state).toBe("open");
});
