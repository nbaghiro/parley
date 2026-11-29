import { expect, test } from "@playwright/test";

import {
  NO_QUIET,
  apiCall,
  candidateId,
  changeRules,
  clockIn,
  eventually,
  messagesOf,
  onOutreachSearch,
  outboxOf,
  peopleCard,
  quietAroundNow,
  reconnectGmailWith,
  sendsAt,
  threadDraft,
  threadNotice,
} from "./helpers";

/* The send checks on the real stack (plan 8, M4), on the `outreach` demo stage: Gmail connected
   (the fake Gmail), no quiet hours, a daily limit of 40 and a postal address in the footer, so an
   approved email goes on the worker's next one-second tick unless a spec changes that. Each spec
   arranges one check through Settings or the real API, then shows what the draft card says: a
   check that would fail holds Approve back with the reason, a check that defers says what the
   email is waiting on and when it goes, and a check that fails once the email is due marks it
   failed, posts "Parley didn't send..." in the thread, and lets it be approved again once the
   reason is gone. Nothing here reaches Google. */

const WAIT = { timeout: 20_000 };

test("a person on the never-contact list can't be approved, and the draft says why", async ({ page, request }) => {
  const { search } = await onOutreachSearch(page, request);
  await page.goto("/rules");
  const list = page.getByRole("region", { name: "Never contact" });
  await list.getByLabel("Email address or LinkedIn profile URL").fill("daniel.reyes@brightledger.example");
  await list.getByRole("button", { name: "Add to the list" }).click();
  await expect(list.getByRole("status")).toHaveText("daniel.reyes@brightledger.example is on the list. Parley won't contact it.");

  await page.goto(`/searches/${search.id}`);
  const card = threadDraft(page, "Daniel Reyes");
  await expect(card.getByTestId("draft-status")).toHaveText("Daniel Reyes is on your never-contact list.");
  await expect(card.getByTestId("draft-status")).toHaveClass(/text-bad/);
  await expect(card.getByRole("button", { name: "Approve and send" })).toBeDisabled();

  // Off the list again, the draft can go.
  await page.goto("/rules");
  await page.getByRole("region", { name: "Never contact" }).getByRole("button", { name: "Remove daniel.reyes@brightledger.example" }).click();
  await page.goto(`/searches/${search.id}`);
  await expect(threadDraft(page, "Daniel Reyes").getByTestId("draft-status")).toHaveText("Waiting for your approval");
  await expect(threadDraft(page, "Daniel Reyes").getByRole("button", { name: "Approve and send" })).toBeEnabled();
});

test("someone written to from another search in the last 90 days can't be approved", async ({ page, request }) => {
  await onOutreachSearch(page, request);
  // Ines was written to from the closed ledger search three weeks ago.
  const card = threadDraft(page, "Ines Moreau");
  await expect(card).toHaveAttribute("data-need", "true");
  await expect(card.getByTestId("draft-status")).toHaveText("Ines was contacted from another search in the last 90 days.");
  await expect(card.getByRole("button", { name: "Approve and send" })).toBeDisabled();
});

test("without a postal address in the footer nothing can be approved", async ({ page, request }) => {
  const { account } = await onOutreachSearch(page, request);
  await changeRules(request, account, (rules) => ({ ...rules, footer: { ...rules.footer, address: "" } }));
  await page.reload();
  const card = threadDraft(page, "Daniel Reyes");
  await expect(card.getByTestId("draft-status")).toHaveText("Add your postal address to the email footer in Settings. Every email needs one.");
  await expect(card.getByRole("button", { name: "Approve and send" })).toBeDisabled();
});

test("a draft approved before its search closed is refused, and then says the search is closed", async ({ page, request }) => {
  const { account, search } = await onOutreachSearch(page, request);
  const card = threadDraft(page, "Daniel Reyes");
  await expect(card.getByRole("button", { name: "Approve and send" })).toBeEnabled();
  // The search is closed elsewhere while this card is on screen.
  const closed = await apiCall(request, account, "PATCH", `/api/searches/${search.id}`, { status: "closed" });
  expect(closed.ok(), await closed.text()).toBe(true);

  const act = page.waitForResponse((r) => r.url().endsWith("/api/act") && r.request().method() === "POST");
  await card.getByRole("button", { name: "Approve and send" }).click();
  const refused = await act;
  expect(refused.status()).toBe(409);
  expect(((await refused.json()) as { detail: { code: string } }).detail.code).toBe("action_refused");
  await expect(card.getByRole("alert")).toHaveText("This search is closed, so nothing more is sent from it.");

  await page.reload();
  const again = threadDraft(page, "Daniel Reyes");
  await expect(again.getByTestId("draft-status")).toHaveText("This search is closed, so nothing more is sent from it.");
  await expect(again.getByRole("button", { name: "Approve and send" })).toBeDisabled();
  const daniel = await candidateId(request, account, search.id, "Daniel Reyes");
  expect((await outboxOf(request, account)).map((r) => r.candidate_id)).not.toContain(daniel);
});

test("quiet hours hold an approved email until they end, and a block found when it's due fails it", async ({ page, request }) => {
  const { account, search } = await onOutreachSearch(page, request);
  const quiet = (await changeRules(request, account, (rules) => ({ ...rules, quiet_hours: quietAroundNow() }))).quiet_hours;
  const daniel = await candidateId(request, account, search.id, "Daniel Reyes");
  const intro = (await messagesOf(request, account, daniel)).find((m) => m.status === "draft")!;

  await page.reload();
  await threadDraft(page, "Daniel Reyes").getByRole("button", { name: "Approve and send" }).click();
  await expect(threadDraft(page, "Daniel Reyes").getByTestId("draft-status")).toHaveText(/^Approved\./);

  // The worker holds it until the end of quiet hours, in the account's time zone.
  const held = await eventually(
    () => messagesOf(request, account, daniel),
    (rows) => {
      const row = rows.find((m) => m.id === intro.id);
      return row?.status === "approved" && new Date(row.due_at!).getTime() > Date.now() + 30 * 60_000;
    },
    WAIT.timeout,
  );
  const due = held.find((m) => m.id === intro.id)!.due_at!;
  expect(clockIn(new Date(due), quiet.tz)).toBe(quiet.to);
  await page.reload();
  const card = threadDraft(page, "Daniel Reyes");
  await expect(card.getByTestId("draft-status")).toHaveText(`Approved. It's within your quiet hours. Sends ${await sendsAt(page, due)}.`);
  await expect(card).not.toHaveAttribute("data-need", "true");
  expect((await outboxOf(request, account)).map((r) => r.message_id)).not.toContain(intro.id);

  // Daniel goes on the never-contact list while it waits; quiet hours end early.
  const blocked = await apiCall(request, account, "POST", "/api/blocks", { value: "daniel.reyes@brightledger.example" });
  expect(blocked.status(), await blocked.text()).toBe(201);
  const { id: blockId } = (await blocked.json()) as { id: string };
  await changeRules(request, account, (rules) => ({ ...rules, quiet_hours: NO_QUIET }));
  await eventually(
    () => messagesOf(request, account, daniel),
    (rows) => rows.find((m) => m.id === intro.id)?.status === "failed",
    WAIT.timeout,
  );
  await page.reload();
  const failed = threadDraft(page, "Daniel Reyes");
  await expect(failed).toHaveAttribute("data-need", "true");
  await expect(failed.getByTestId("draft-status")).toHaveText("Daniel Reyes is on your never-contact list.");
  await expect(failed.getByRole("button", { name: "Approve and send" })).toBeDisabled();
  await expect(threadNotice(page, "Parley didn't send the intro to Daniel Reyes. Daniel Reyes is on your never-contact list.")).toBeVisible();
  expect((await outboxOf(request, account)).map((r) => r.message_id)).not.toContain(intro.id);

  // Off the list again, the failed email can be approved again, and it goes.
  expect((await apiCall(request, account, "DELETE", `/api/blocks/${blockId}`)).status()).toBe(204);
  await page.reload();
  const retry = threadDraft(page, "Daniel Reyes");
  await expect(retry.getByTestId("draft-status")).toHaveText("Daniel Reyes is on your never-contact list.");
  await retry.getByRole("button", { name: "Approve and send" }).click();
  await expect(retry.getByTestId("draft-status")).toHaveText(/^Approved\./);
  await eventually(
    () => outboxOf(request, account),
    (rows) => rows.some((r) => r.message_id === intro.id),
    WAIT.timeout,
  );
});

test("the daily limit holds the next email until tomorrow", async ({ page, request }) => {
  const { account, search } = await onOutreachSearch(page, request);
  await changeRules(request, account, (rules) => ({ ...rules, daily_limit: 1 }));
  const daniel = await candidateId(request, account, search.id, "Daniel Reyes");
  const maya = await candidateId(request, account, search.id, "Maya Okafor");

  // The first email today goes.
  await page.reload();
  await threadDraft(page, "Daniel Reyes").getByRole("button", { name: "Approve and send" }).click();
  await eventually(
    () => messagesOf(request, account, daniel),
    (rows) => rows.some((m) => m.status === "sent"),
    WAIT.timeout,
  );

  // Maya's intro, once the Writer drafts it, waits for tomorrow.
  const people = peopleCard(page, "5 proposed people");
  await people.getByRole("checkbox", { name: "Select Maya Okafor" }).click();
  await people.getByRole("button", { name: "Approve selected" }).click();
  const card = threadDraft(page, "Maya Okafor");
  await expect(card).toBeVisible(WAIT);
  await card.getByRole("button", { name: "Approve and send" }).click();
  const held = await eventually(
    () => messagesOf(request, account, maya),
    (rows) => rows.some((m) => m.status === "approved" && new Date(m.due_at!).getTime() > Date.now() + 60_000),
    WAIT.timeout,
  );
  const due = held.find((m) => m.status === "approved")!.due_at!;
  expect(clockIn(new Date(due))).toBe("00:00");
  await page.reload();
  await expect(threadDraft(page, "Maya Okafor").getByTestId("draft-status")).toHaveText(`Approved. Today's sending limit is reached. Sends ${await sendsAt(page, due)}.`);
  const outbox = await outboxOf(request, account);
  expect(outbox.filter((r) => r.candidate_id === daniel)).toHaveLength(1);
  expect(outbox.map((r) => r.candidate_id)).not.toContain(maya);
});

test("a send Gmail keeps failing is marked failed, and goes once it's approved again", async ({ page, request }) => {
  // Two waits on the worker (the failed retries, then the send) and two Gmail reconnects can
  // outlast the default 30s when the whole suite runs in parallel.
  test.slow();
  const { account, search } = await onOutreachSearch(page, request);
  const daniel = await candidateId(request, account, search.id, "Daniel Reyes");
  const intro = (await messagesOf(request, account, daniel)).find((m) => m.status === "draft")!;
  // A grant that connects, then every send fails as if Gmail couldn't be reached (the fake's "unreachable"
  // code). The e2e worker retries after a second instead of five minutes.
  await reconnectGmailWith(page, "fake-gmail-unreachable");

  await page.goto(`/searches/${search.id}`);
  await threadDraft(page, "Daniel Reyes").getByRole("button", { name: "Approve and send" }).click();
  await eventually(
    () => messagesOf(request, account, daniel),
    (rows) => rows.find((m) => m.id === intro.id)?.status === "failed",
    WAIT.timeout,
  );
  await page.reload();
  const card = threadDraft(page, "Daniel Reyes");
  await expect(card).toHaveAttribute("data-need", "true");
  await expect(card.getByTestId("draft-status")).toHaveText("Gmail didn't take it: Gmail couldn't be reached (ConnectError).");
  await expect(card.getByTestId("draft-status")).toHaveClass(/text-bad/);
  await expect(threadNotice(page, "Parley didn't send the intro to Daniel Reyes. Gmail didn't take it: Gmail couldn't be reached (ConnectError).")).toBeVisible();
  expect((await outboxOf(request, account)).map((r) => r.message_id)).not.toContain(intro.id);

  // Gmail connected again with a grant that works; the failed intro is approved again and goes.
  await reconnectGmailWith(page, "fake-gmail-ok");
  await page.goto(`/searches/${search.id}`);
  const retry = threadDraft(page, "Daniel Reyes");
  await retry.getByRole("button", { name: "Approve and send" }).click();
  await expect(retry.getByTestId("draft-status")).toHaveText(/^Approved\./);
  await expect(retry).not.toHaveAttribute("data-need", "true");
  await eventually(
    () => outboxOf(request, account),
    (rows) => rows.some((r) => r.message_id === intro.id),
    WAIT.timeout,
  );
  expect((await messagesOf(request, account, daniel)).find((m) => m.id === intro.id)?.status).toBe("sent");
});

test("a send Gmail may have taken (no answer in time) is failed for review straight away, never sent again", async ({ page, request }) => {
  const { account, search } = await onOutreachSearch(page, request);
  const daniel = await candidateId(request, account, search.id, "Daniel Reyes");
  const intro = (await messagesOf(request, account, daniel)).find((m) => m.status === "draft")!;
  // A grant that connects, then every send times out waiting for Gmail's answer (the fake's
  // "timeout" code). Gmail may have taken it, so it isn't retried.
  await reconnectGmailWith(page, "fake-gmail-timeout");

  await page.goto(`/searches/${search.id}`);
  await threadDraft(page, "Daniel Reyes").getByRole("button", { name: "Approve and send" }).click();
  await eventually(
    () => messagesOf(request, account, daniel),
    (rows) => rows.find((m) => m.id === intro.id)?.status === "failed",
    WAIT.timeout,
  );
  await page.reload();
  const card = threadDraft(page, "Daniel Reyes");
  const unconfirmed = "Parley started sending this but didn't hear back from Gmail, so it may have gone. Check your Gmail Sent folder before you approve it again.";
  await expect(card).toHaveAttribute("data-need", "true");
  await expect(card.getByTestId("draft-status")).toHaveText(unconfirmed);
  await expect(threadNotice(page, `Parley didn't send the intro to Daniel Reyes. ${unconfirmed}`)).toBeVisible();
  // The worker's next ticks leave it failed: one attempt, no retry.
  await page.waitForTimeout(2_500);
  expect((await messagesOf(request, account, daniel)).find((m) => m.id === intro.id)?.status).toBe("failed");
});
