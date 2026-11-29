import { expect, test, type BrowserContext, type Page } from "@playwright/test";

import {
  INTRO_SUBJECT,
  NO_QUIET,
  PRIYA,
  changeRules,
  clockIn,
  sendsAt,
  candidateId,
  candidateSheet,
  draftCard,
  eventually,
  expectSidebarCounts,
  messagesOf,
  needsOf,
  onActiveSearch,
  onOutreachSearch,
  onPriyaDraft,
  peopleCard,
  quietAroundNow,
  stageOf,
  thread,
  threadDraft,
} from "./helpers";

/* Draft cards on the real stack (plan 5 and 8, M4). The active demo account has Gmail connected
   (fake credentials; the e2e API sends through a fake Gmail) and an intro to Priya Natarajan
   waiting for approval. The candidate sheet lists the drafts waiting for a person under
   "Outreach", as the same draft card the thread shows. Approving hands the message to the worker,
   which sends it once the send checks pass, or holds it until quiet hours end. The account's
   quiet hours (18:30 to 08:30 in Toronto) would make that depend on the time of day, so each spec
   that approves sets them first: covering now to see the hold, or none to see the send. Editing
   and discarding go through POST /api/act; the sidebar's needs counts follow. Approving a proposed
   person has the Writer find an address and draft their intro. */

const WRITER_WAIT = { timeout: 20_000 };

test("a waiting intro shows in the sheet with its sender and subject, and Approve and send hands it to the worker, which holds it for quiet hours", async ({ page, request }) => {
  const { account, search, priya, draft, card } = await onPriyaDraft(page, request);
  const quiet = (await changeRules(request, account, (rules) => ({ ...rules, quiet_hours: quietAroundNow() }))).quiet_hours;
  const before = await needsOf(request, account, search.id);

  await expect(card).toHaveAttribute("data-need", "true");
  await expect(card).toContainText(`from ${account.email}`);
  await expect(card).toContainText(INTRO_SUBJECT);
  await expect(card.getByTestId("draft-body")).toHaveText(draft.body);
  await expect(card.getByTestId("draft-status")).toContainText("Waiting for your approval");

  const act = page.waitForResponse((r) => r.url().endsWith("/api/act") && r.request().method() === "POST");
  await card.getByRole("button", { name: "Approve and send" }).click();
  const response = await act;
  expect(response.status(), await response.text()).toBe(200);
  expect(response.request().postDataJSON()).toMatchObject({ verb: "approve", ref: `draft:message:${draft.id}` });

  // Approved now, and no longer amber.
  await expect(card.getByTestId("draft-status")).toHaveText(/^Approved\./);
  await expect(card).not.toHaveAttribute("data-need", "true");
  // The worker holds it until quiet hours end, in the account's time zone.
  const after = await eventually(
    () => messagesOf(request, account, priya),
    (rows) => {
      const row = rows.find((m) => m.id === draft.id);
      return row?.status === "approved" && new Date(row.due_at!).getTime() > Date.now() + 30 * 60_000;
    },
  );
  const due = after.find((m) => m.id === draft.id)!.due_at!;
  expect(clockIn(new Date(due), quiet.tz)).toBe(quiet.to);
  await page.reload();
  const held = draftCard(page, PRIYA);
  await expect(held.getByTestId("draft-status")).toHaveText(`Approved. It's within your quiet hours. Sends ${await sendsAt(page, due)}.`);
  // The sheet is modal; closing it shows the sidebar, whose counts no longer include the draft.
  await page.keyboard.press("Escape");
  await expect(candidateSheet(page)).toHaveCount(0);
  await expectSidebarCounts(page, search.id, { search: before.search - 1, total: before.total - 1 });
});

test("A approves the draft that has focus, the worker sends it, and the sheet's S doesn't skip the person behind it", async ({ page, request }) => {
  const { account, priya, draft, card } = await onPriyaDraft(page, request);
  await changeRules(request, account, (rules) => ({ ...rules, quiet_hours: NO_QUIET }));
  await card.focus();
  // S skips an approved person in the sheet, but not while a draft has focus.
  await page.keyboard.press("s");
  await expect(card).toBeFocused();
  expect(await stageOf(request, account, priya)).toBe("approved");

  await page.keyboard.press("a");
  await expect(card.getByTestId("draft-status")).toHaveText(/^Approved\./);
  // With no quiet hours the worker sends it on its next tick, and she's contacted.
  const sent = await eventually(
    () => messagesOf(request, account, priya),
    (rows) => rows.find((m) => m.id === draft.id)?.status === "sent",
  );
  expect(sent.find((m) => m.id === draft.id)!.sent_at).not.toBeNull();
  expect(await stageOf(request, account, priya)).toBe("contacted");
});

test("E edits the draft, Escape cancels, Ctrl+Enter saves, and the change stays after a reload", async ({ page, request }) => {
  const { account, priya, draft, card } = await onPriyaDraft(page, request);

  await card.focus();
  await page.keyboard.press("e");
  const form = card.getByRole("form", { name: "Edit draft" });
  await expect(form).toBeVisible();
  await form.getByLabel("Message").fill("Something I don't want to keep.");
  await form.getByLabel("Message").press("Escape");
  await expect(form).toHaveCount(0);
  await expect(card.getByTestId("draft-body")).toHaveText(draft.body);

  await card.getByRole("button", { name: "Edit" }).click();
  await form.getByLabel("Subject").fill("");
  await card.getByRole("button", { name: "Save" }).click();
  await expect(form.getByRole("alert")).toHaveText("Add a subject line.");

  const body = "Hi Priya, your ledger work at Coastline is close to what Northwind is building. Open to a short call this week?";
  await form.getByLabel("Subject").fill("Ledger work at Northwind");
  await form.getByLabel("Message").fill(body);
  const act = page.waitForResponse((r) => r.url().endsWith("/api/act") && r.request().method() === "POST");
  await form.getByLabel("Message").press("Control+Enter");
  const response = await act;
  expect(response.status(), await response.text()).toBe(200);
  expect(response.request().postDataJSON()).toMatchObject({ verb: "edit", ref: `draft:message:${draft.id}`, args: { subject: "Ledger work at Northwind", body } });
  await expect(card.getByRole("status")).toHaveText("Your changes are saved.");
  await expect(card.getByTestId("draft-body")).toHaveText(body);

  const stored = (await messagesOf(request, account, priya)).find((m) => m.id === draft.id)!;
  expect(stored).toMatchObject({ subject: "Ledger work at Northwind", body, status: "draft" });

  await page.reload();
  const again = draftCard(page, PRIYA);
  await expect(again.getByTestId("draft-body")).toHaveText(body);
  await expect(again).toContainText("Ledger work at Northwind");
});

test("Discard asks first, then the draft leaves the sheet and stops counting", async ({ page, request }) => {
  const { account, search, priya, draft, card } = await onPriyaDraft(page, request);
  const before = await needsOf(request, account, search.id);

  await card.getByRole("button", { name: "Discard" }).click();
  await expect(card).toContainText(`Discard this draft? Nothing will be sent to ${PRIYA}.`);
  await card.getByRole("button", { name: "Keep it" }).click();
  await expect(card.getByRole("button", { name: "Approve and send" })).toBeVisible();

  await card.getByRole("button", { name: "Discard" }).click();
  const act = page.waitForResponse((r) => r.url().endsWith("/api/act") && r.request().method() === "POST");
  await card.getByRole("button", { name: "Discard", exact: true }).click();
  expect((await act).status()).toBe(200);

  // The message is gone or no longer a draft, and the sheet drops it on its next read.
  await eventually(
    () => messagesOf(request, account, priya),
    (rows) => !rows.some((m) => m.id === draft.id && m.status === "draft"),
  );
  await expect(draftCard(page, PRIYA)).toHaveCount(0, { timeout: 10_000 });
  await expect(candidateSheet(page).getByRole("region", { name: "Outreach" })).toContainText("Nothing drafted or sent yet.");
  await page.keyboard.press("Escape");
  await expect(candidateSheet(page)).toHaveCount(0);
  await expectSidebarCounts(page, search.id, { search: before.search - 1, total: before.total - 1 });
});

test("a failed action says so on the card and changes nothing", async ({ page, request }) => {
  const { account, priya, draft, card } = await onPriyaDraft(page, request);
  await changeRules(request, account, (rules) => ({ ...rules, quiet_hours: NO_QUIET }));
  await page.route("**/api/act", (route) => route.abort("connectionrefused"));
  await card.getByRole("button", { name: "Approve and send" }).click();
  await expect(card.getByRole("alert")).toHaveText("Parley's server can't be reached. Check your connection and try again.");
  expect((await messagesOf(request, account, priya)).find((m) => m.id === draft.id)?.status).toBe("draft");

  await page.unroute("**/api/act");
  await card.getByRole("button", { name: "Approve and send" }).click();
  await expect(card.getByRole("alert")).toHaveCount(0);
  await eventually(
    () => messagesOf(request, account, priya),
    (rows) => rows.find((m) => m.id === draft.id)?.status === "sent",
  );
});

test("the sheet says when nothing is drafted yet, and when the messages can't be loaded", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const maya = await candidateId(request, account, search.id, "Maya Okafor");

  await page.route(/\/api\/messages\?candidate=/, (route) => route.abort("connectionrefused"));
  await page.goto(`/searches/${search.id}?candidate=${maya}`);
  const sheet = candidateSheet(page);
  const outreach = sheet.getByRole("region", { name: "Outreach" });
  await expect(outreach.getByRole("alert")).toHaveText("Parley's server can't be reached. Check your connection and try again.");
  await page.unroute(/\/api\/messages\?candidate=/);
  await outreach.getByRole("button", { name: "Try again" }).click();
  await expect(outreach).toContainText("Nothing drafted or sent yet. Parley drafts an intro after you approve someone.");
});

test("a person with history shows what was sent and what they replied", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const kwame = await candidateId(request, account, search.id, "Kwame Mensah");
  await page.goto(`/searches/${search.id}?candidate=${kwame}`);
  // The intro, Kwame's reply and the answer that went back (api/app/demo.py).
  const history = candidateSheet(page).getByRole("list", { name: "Sent and received" });
  await expect(history.getByRole("listitem")).toHaveCount(3);
  await expect(history.getByRole("listitem").nth(0)).toContainText("You");
  await expect(history.getByRole("listitem").nth(1)).toContainText("Kwame");
  await expect(history.getByRole("listitem").nth(2)).toContainText("You");
  await expect(candidateSheet(page).locator('[data-card="draft"]')).toHaveCount(0);
  // His reply's card says the answer went, with nothing left to do.
  const reply = candidateSheet(page).locator('[data-card="reply"]');
  await expect(reply.getByTestId("reply-status")).toHaveText(/^Answer sent/);
  await expect(reply.getByRole("button")).toHaveCount(0);
});

test("approving a proposed person has the Writer draft their intro", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const maya = await candidateId(request, account, search.id, "Maya Okafor");
  const card = peopleCard(page, "2 proposed people");
  await card.getByRole("checkbox", { name: "Select Maya Okafor" }).click();
  await card.getByRole("button", { name: "Approve selected" }).click();
  await expect(peopleCard(page, "1 proposed person").getByRole("status")).toHaveText("Approved 1 person.");

  // The Writer finds an address (or falls back to LinkedIn) and drafts the first message.
  const rows = await eventually(
    () => messagesOf(request, account, maya),
    (all) => all.some((m) => m.speaker === "writer" && m.status === "draft"),
    WRITER_WAIT.timeout,
  );
  const draft = rows.find((m) => m.speaker === "writer" && m.status === "draft")!;
  expect(["email", "linkedin"]).toContain(draft.channel);

  // The Writer's message lands in the open thread with the draft card, without a reload.
  const inThread = thread(page).getByRole("region", { name: /to Maya Okafor$/ });
  await expect(inThread).toBeVisible(WRITER_WAIT);
  await expect(inThread.getByTestId("draft-body")).toHaveText(draft.body);

  // The same draft waits in her candidate sheet.
  await page.goto(`/searches/${search.id}?candidate=${maya}`);
  const drafted = candidateSheet(page).getByRole("region", { name: /to Maya Okafor$/ });
  await expect(drafted).toBeVisible(WRITER_WAIT);
  await expect(drafted.getByTestId("draft-body")).toHaveText(draft.body);
  await expect(drafted).toHaveAttribute("data-need", "true");
});

/* Each action failing once, on the outreach stage (an intro email to Daniel Reyes and a LinkedIn
   note to Leah Park). The server's answer to that one POST /api/act is a 500 with no detail, so
   the card's own words for the action show; everything else goes to the real API. */

/** Fails the next POST /api/act for `verb` with a bare 500, and lets every other request through. */
async function failOnce(page: Page, verb: string): Promise<void> {
  let failed = false;
  await page.route("**/api/act", async (route) => {
    const body = route.request().postDataJSON() as { verb?: string } | null;
    if (!failed && body?.verb === verb) {
      failed = true;
      await route.fulfill({ status: 500, json: {} });
      return;
    }
    await route.continue();
  });
}

/** Keeps LinkedIn out of the test: the profile a note opens is answered locally. */
async function stubLinkedIn(context: BrowserContext): Promise<void> {
  await context.route(/linkedin\.com/, (route) => route.fulfill({ status: 200, contentType: "text/html", body: "<title>LinkedIn</title>" }));
}

test("a failed edit keeps the form and what was typed, changes nothing, and saves on the next try", async ({ page, request }) => {
  const { account, search } = await onOutreachSearch(page, request);
  const daniel = await candidateId(request, account, search.id, "Daniel Reyes");
  const before = (await messagesOf(request, account, daniel)).find((m) => m.status === "draft")!;
  const card = threadDraft(page, "Daniel Reyes");

  await failOnce(page, "edit");
  await card.getByRole("button", { name: "Edit" }).click();
  const form = card.getByRole("form", { name: "Edit draft" });
  const body = "Hi Daniel, a shorter version: open to a call about Northwind's ledger team?";
  await form.getByLabel("Message").fill(body);
  await card.getByRole("button", { name: "Save" }).click();
  await expect(card.getByRole("alert")).toHaveText("Your changes couldn't be saved. Try again.");
  await expect(form.getByLabel("Message")).toHaveValue(body);
  expect((await messagesOf(request, account, daniel)).find((m) => m.id === before.id)).toMatchObject({ body: before.body, subject: before.subject, status: "draft" });

  await page.unroute("**/api/act");
  await card.getByRole("button", { name: "Save" }).click();
  await expect(card.getByRole("status")).toHaveText("Your changes are saved.");
  await expect(card.getByTestId("draft-body")).toHaveText(body);
  expect((await messagesOf(request, account, daniel)).find((m) => m.id === before.id)?.body).toBe(body);
});

test("a failed discard keeps the draft and the question, and discards on the next try", async ({ page, request }) => {
  const { account, search } = await onOutreachSearch(page, request);
  const daniel = await candidateId(request, account, search.id, "Daniel Reyes");
  const before = (await messagesOf(request, account, daniel)).find((m) => m.status === "draft")!;
  const card = threadDraft(page, "Daniel Reyes");

  await failOnce(page, "discard");
  await card.getByRole("button", { name: "Discard" }).click();
  await card.getByRole("button", { name: "Discard", exact: true }).click();
  await expect(card.getByRole("alert")).toHaveText("This draft couldn't be discarded. Try again.");
  await expect(card).toContainText("Discard this draft? Nothing will be sent to Daniel Reyes.");
  expect((await messagesOf(request, account, daniel)).find((m) => m.id === before.id)).toMatchObject({ body: before.body, status: "draft" });

  await page.unroute("**/api/act");
  await card.getByRole("button", { name: "Discard", exact: true }).click();
  await expect(card.getByTestId("draft-status")).toHaveText("Discarded. Nothing was sent.");
  await eventually(
    () => messagesOf(request, account, daniel),
    (rows) => !rows.some((m) => m.id === before.id && m.status === "draft"),
  );
});

test("failing to record Copy and open, then I sent it, says so each time and works on the next try", async ({ page, request, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await stubLinkedIn(context);
  const { account, search } = await onOutreachSearch(page, request);
  const leah = await candidateId(request, account, search.id, "Leah Park");
  const note = (await messagesOf(request, account, leah)).find((m) => m.status === "draft" && m.channel === "linkedin")!;
  const card = threadDraft(page, "Leah Park");
  const stage = await stageOf(request, account, leah);

  await failOnce(page, "copy_open");
  const popup = page.waitForEvent("popup");
  await card.getByRole("button", { name: "Copy and open LinkedIn" }).click();
  await (await popup).close();
  await expect(card.getByRole("alert")).toHaveText("Parley couldn't record that you opened LinkedIn. You can still send the note.");
  await expect(card.getByTestId("draft-status")).toHaveText("You send this one on LinkedIn.");
  expect((await messagesOf(request, account, leah)).find((m) => m.id === note.id)).toMatchObject({ body: note.body, status: "draft" });

  await page.unroute("**/api/act");
  const again = page.waitForEvent("popup");
  await card.getByRole("button", { name: "Copy and open LinkedIn" }).click();
  await (await again).close();
  await expect(card.getByRole("status")).toHaveText("The note is copied. Paste it into LinkedIn, send it, then mark it sent here.");
  await expect(card.getByTestId("draft-status")).toHaveText(/^Opened at .+\. Mark it sent once it's gone\.$/);

  await failOnce(page, "mark_sent");
  await card.getByRole("button", { name: "I sent it" }).click();
  await expect(card.getByRole("alert")).toHaveText("This note couldn't be marked sent. Try again.");
  expect((await messagesOf(request, account, leah)).find((m) => m.id === note.id)?.status).toBe("draft");
  expect(await stageOf(request, account, leah)).toBe(stage);

  await page.unroute("**/api/act");
  await card.getByRole("button", { name: "I sent it" }).click();
  await expect(card.getByRole("status")).toHaveText("Marked sent. Leah Park is now contacted.");
  expect((await messagesOf(request, account, leah)).find((m) => m.id === note.id)?.status).toBe("sent");
  expect(await stageOf(request, account, leah)).toBe("contacted");
});

test("when the clipboard is refused, Copy and open still opens LinkedIn and records it, and says to copy by hand", async ({ page, request, context }) => {
  await stubLinkedIn(context);
  // A browser that refuses the clipboard, as one does without the permission or on an insecure page.
  await context.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: () => Promise.reject(new DOMException("Write permission denied.", "NotAllowedError")) },
    });
  });
  const { account, search } = await onOutreachSearch(page, request);
  const leah = await candidateId(request, account, search.id, "Leah Park");
  const note = (await messagesOf(request, account, leah)).find((m) => m.status === "draft" && m.channel === "linkedin")!;
  const card = threadDraft(page, "Leah Park");

  const popup = page.waitForEvent("popup");
  const act = page.waitForResponse((r) => r.url().endsWith("/api/act") && r.request().method() === "POST");
  await card.getByRole("button", { name: "Copy and open LinkedIn" }).click();
  await (await popup).close();
  const recorded = await act;
  expect(recorded.status()).toBe(200);
  expect(recorded.request().postDataJSON()).toMatchObject({ verb: "copy_open", ref: `draft:message:${note.id}` });
  await expect(card.getByRole("alert")).toHaveText("The note couldn't be copied. Select the text above and copy it, then mark it sent here.");
  await expect(card.getByTestId("draft-status")).toHaveText(/^Opened at /);
  await expect(card.getByTestId("draft-body")).toHaveText(note.body);

  await card.getByRole("button", { name: "I sent it" }).click();
  await expect(card.getByRole("status")).toHaveText("Marked sent. Leah Park is now contacted.");
  expect((await messagesOf(request, account, leah)).find((m) => m.id === note.id)?.status).toBe("sent");
});

test("the sheet's Outreach section shows it's loading until the messages arrive", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const priya = await candidateId(request, account, search.id, PRIYA);
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(/\/api\/messages\?candidate=/, async (route) => {
    await held;
    await route.continue();
  });
  await page.goto(`/searches/${search.id}?candidate=${priya}`);
  const outreach = candidateSheet(page).getByRole("region", { name: "Outreach" });
  await expect(outreach).toHaveAttribute("aria-busy", "true");
  await expect(outreach.locator('[data-card="draft"]')).toHaveCount(0);
  release();
  await expect(outreach).not.toHaveAttribute("aria-busy", "true");
  await expect(draftCard(page, PRIYA)).toBeVisible();
});
