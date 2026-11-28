import { expect, test, type APIRequestContext, type BrowserContext, type Page } from "@playwright/test";

import {
  apiGet,
  outboxOf,
  send,
  sendsAt,
  threadNotice,
  candidateId,
  candidateSheet,
  cardData,
  eventually,
  messagesOf,
  newAccount,
  openAs,
  peopleCard,
  stageOf,
  thread,
  type SeededAccount,
  type SearchSummary,
} from "./helpers";

/* Outreach on the real stack (plan 2 steps 3 and 4, M4), on the `outreach` demo stage: Gmail
   connected, no quiet hours (so an approved email goes on the worker's next one-second tick, through
   the fake Gmail), and a live Payments search whose thread holds the Writer's draft cards: an
   intro email to Daniel Reyes, a LinkedIn note to Leah Park (no address found), and a follow-up to
   Tomás Alvarez approved for later. Five proposed people show what the Writer does after an
   approval: Maya Okafor's address is found and verified, Owen Grant works at a company with no
   domain to search and Nina Volkova's address fails verification, so both get a LinkedIn note,
   Ravi Shah's address can't be checked and he has no LinkedIn, so the Writer can't draft until
   asked again, and Elena Petrova's domain accepts any address, so hers is risky. Asking Parley
   in the conversation for a different version of a message hands it back to the Writer.
   Nothing here reaches Google, LinkedIn, Findymail or MillionVerifier. */

const WAIT = { timeout: 20_000 };

async function onOutreach(page: Page, request: APIRequestContext): Promise<{ account: SeededAccount; search: SearchSummary }> {
  const account = await newAccount(request, "outreach");
  const searches = await apiGet<SearchSummary[]>(request, account, "/api/searches");
  const search = searches.find((s) => s.status === "live");
  if (!search) throw new Error(`${account.email} has no live search`);
  await openAs(page, account, `/searches/${search.id}`);
  await expect(thread(page).locator('[data-card="draft"]').first()).toBeVisible();
  return { account, search };
}

/** A draft card in the thread by the person it's to. */
function draftIn(page: Page, name: string) {
  return thread(page).getByRole("region", { name: new RegExp(`to ${name}$`) }).and(page.locator('[data-card="draft"]'));
}

/** Keeps LinkedIn out of the test: the profile a note opens is answered locally. */
async function stubLinkedIn(context: BrowserContext) {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await context.route(/linkedin\.com/, (route) => route.fulfill({ status: 200, contentType: "text/html", body: "<title>LinkedIn</title>" }));
}

test("the thread shows each waiting message as a draft card in its own state", async ({ page, request }) => {
  const { account } = await onOutreach(page, request);

  const daniel = draftIn(page, "Daniel Reyes");
  await expect(daniel).toHaveAccessibleName("Intro email to Daniel Reyes");
  await expect(daniel).toHaveAttribute("data-need", "true");
  await expect(daniel).toContainText(`from ${account.email}`);
  await expect(daniel).toContainText("To daniel.reyes@brightledger.example, verified");
  await expect(daniel).toContainText("Senior Backend Engineer, Payments at Northwind");
  await expect(daniel.getByTestId("draft-status")).toHaveText("Waiting for your approval");
  await expect(daniel.getByRole("button", { name: "Approve and send" })).toBeEnabled();

  const leah = draftIn(page, "Leah Park");
  await expect(leah).toHaveAttribute("data-need", "true");
  await expect(leah).toContainText("you send it on LinkedIn");
  await expect(leah.getByRole("button", { name: "Approve and send" })).toHaveCount(0);
  await expect(leah.getByRole("button", { name: "Copy and open LinkedIn" })).toBeVisible();
  await expect(leah.getByRole("button", { name: "I sent it" })).toBeVisible();
  await expect(leah.getByTestId("draft-status")).toHaveText("You send this one on LinkedIn.");

  const tomas = draftIn(page, "Tomás Alvarez");
  await expect(tomas).toHaveAccessibleName("Follow-up email to Tomás Alvarez");
  await expect(tomas).not.toHaveAttribute("data-need", "true");
  await expect(tomas.getByTestId("draft-status")).toHaveText(/^Approved\. Sends /);
  await expect(tomas.getByRole("button", { name: "Edit" })).toBeVisible();
});

test("approving an intro sends it from Gmail, moves the person to contacted, and the Writer drafts the follow-up", async ({ page, request }) => {
  const { account, search } = await onOutreach(page, request);
  const id = await candidateId(request, account, search.id, "Daniel Reyes");
  const intro = (await messagesOf(request, account, id)).find((m) => m.status === "draft")!;
  const daniel = draftIn(page, "Daniel Reyes");

  await daniel.getByRole("button", { name: "Approve and send" }).click();
  await expect(daniel.getByTestId("draft-status")).toHaveText(/^Approved\./);
  await expect(daniel).not.toHaveAttribute("data-need", "true");

  // The worker sends it on its next tick: no quiet hours on this account.
  const sent = await eventually(
    () => messagesOf(request, account, id),
    (rows) => rows.find((m) => m.id === intro.id)?.status === "sent",
  );
  expect(sent.find((m) => m.id === intro.id)!.sent_at).not.toBeNull();
  expect(await stageOf(request, account, id)).toBe("contacted");

  // The next step of the sequence is drafted for approval, and posted in the open thread.
  const after = await eventually(
    () => messagesOf(request, account, id),
    (rows) => rows.some((m) => m.id !== intro.id && m.status === "draft"),
    WAIT.timeout,
  );
  const followUp = after.find((m) => m.id !== intro.id && m.status === "draft")!;
  expect(followUp.subject).toBe("Re: Senior Backend Engineer, Payments at Northwind");
  const card = thread(page).getByRole("region", { name: "Follow-up email to Daniel Reyes" });
  await expect(card).toBeVisible(WAIT);
  await expect(card.getByTestId("draft-body")).toHaveText(followUp.body);

  // After a reload the intro reads as sent, with nothing left to do on it.
  await page.reload();
  const again = thread(page).getByRole("region", { name: "Intro email to Daniel Reyes" });
  await expect(again.getByTestId("draft-status")).toHaveText(/^Sent /);
  await expect(again.getByRole("button")).toHaveCount(0);
});

test("a LinkedIn note is copied, its profile opened, then marked sent by the recruiter", async ({ page, request, context }) => {
  await stubLinkedIn(context);
  const { account, search } = await onOutreach(page, request);
  const id = await candidateId(request, account, search.id, "Leah Park");
  const note = (await messagesOf(request, account, id)).find((m) => m.status === "draft" && m.channel === "linkedin")!;
  const profile = String(((await cardData(request, account, `draft:message:${note.id}`)).candidate as { linkedin: string }).linkedin);
  const leah = draftIn(page, "Leah Park");

  const popup = page.waitForEvent("popup");
  const act = page.waitForResponse((r) => r.url().endsWith("/api/act") && r.request().method() === "POST");
  await leah.getByRole("button", { name: "Copy and open LinkedIn" }).click();
  expect((await popup).url()).toBe(new URL(profile).toString());
  expect((await act).request().postDataJSON()).toMatchObject({ verb: "copy_open", ref: `draft:message:${note.id}` });
  await expect(leah.getByRole("status")).toHaveText("The note is copied. Paste it into LinkedIn, send it, then mark it sent here.");
  await expect(leah.getByTestId("draft-status")).toHaveText(/^Opened at .+\. Mark it sent once it's gone\.$/);
  await expect(leah.getByRole("button", { name: "I sent it" })).toHaveClass(/bg-pri/);
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(note.body);
  // Nothing went anywhere: Parley never sends on LinkedIn.
  expect((await messagesOf(request, account, id)).find((m) => m.id === note.id)?.status).toBe("draft");

  await leah.getByRole("button", { name: "I sent it" }).click();
  await expect(leah.getByRole("status")).toHaveText("Marked sent. Leah Park is now contacted.");
  await expect(leah.getByTestId("draft-status")).toHaveText(/^Marked sent/);
  await expect(leah).not.toHaveAttribute("data-need", "true");
  expect((await messagesOf(request, account, id)).find((m) => m.id === note.id)?.status).toBe("sent");
  expect(await stageOf(request, account, id)).toBe("contacted");
});

test("a LinkedIn note is held to LinkedIn's 300 characters when edited", async ({ page, request }) => {
  const { account, search } = await onOutreach(page, request);
  const id = await candidateId(request, account, search.id, "Leah Park");
  const leah = draftIn(page, "Leah Park");
  await leah.getByRole("button", { name: "Edit" }).click();
  const box = leah.getByLabel("Note");
  await expect(leah.getByLabel("Subject")).toHaveCount(0);
  await box.fill("x".repeat(301));
  await expect(leah.getByText("301 of 300")).toBeVisible();
  await leah.getByRole("button", { name: "Save" }).click();
  await expect(leah.getByRole("alert")).toHaveText("LinkedIn notes are limited to 300 characters. This one has 301.");

  const text = "Hi Leah, your payments work at Northbeam is close to what Northwind is building. Open to connecting?";
  await box.fill(text);
  await leah.getByRole("button", { name: "Save" }).click();
  await expect(leah.getByRole("status")).toHaveText("Your changes are saved.");
  expect((await messagesOf(request, account, id)).find((m) => m.channel === "linkedin")?.body).toBe(text);
});

test("an approved follow-up can still be edited before it goes, and discarded", async ({ page, request }) => {
  const { account, search } = await onOutreach(page, request);
  const id = await candidateId(request, account, search.id, "Tomás Alvarez");
  const followUp = (await messagesOf(request, account, id)).find((m) => m.status === "approved")!;
  const tomas = draftIn(page, "Tomás Alvarez");

  await tomas.getByRole("button", { name: "Edit" }).click();
  const body = "Hi Tomás, following up on the payments role at Northwind. Is a short call next week possible?";
  await tomas.getByLabel("Message").fill(body);
  await tomas.getByLabel("Message").press("Control+Enter");
  await expect(tomas.getByRole("status")).toHaveText("Your changes are saved.");
  const edited = (await messagesOf(request, account, id)).find((m) => m.id === followUp.id)!;
  expect(edited).toMatchObject({ body, status: "approved" });

  await tomas.getByRole("button", { name: "Discard" }).click();
  await tomas.getByRole("button", { name: "Discard", exact: true }).click();
  await expect(tomas.getByTestId("draft-status")).toHaveText("Discarded. Nothing was sent.");
  await expect(tomas.getByRole("button")).toHaveCount(0);
  expect((await messagesOf(request, account, id)).some((m) => m.id === followUp.id)).toBe(false);

  // The thread still shows what was discarded after a reload.
  await page.reload();
  await expect(draftIn(page, "Tomás Alvarez").getByTestId("draft-status")).toHaveText("Discarded. Nothing was sent.");
});

test("approving someone has the Writer find and verify their work address and draft an intro", async ({ page, request }) => {
  const { account, search } = await onOutreach(page, request);
  const id = await candidateId(request, account, search.id, "Maya Okafor");
  const people = peopleCard(page, "5 proposed people");
  await people.getByRole("checkbox", { name: "Select Maya Okafor" }).click();
  await people.getByRole("button", { name: "Approve selected" }).click();

  const maya = thread(page).getByRole("region", { name: "Intro email to Maya Okafor" });
  await expect(maya).toBeVisible(WAIT);
  await expect(maya).toContainText("To maya.okafor@lumenpay.example, verified");
  await expect(maya).toHaveAttribute("data-need", "true");
  const draft = (await messagesOf(request, account, id)).find((m) => m.status === "draft")!;
  await expect(maya.getByTestId("draft-body")).toHaveText(draft.body);

  // Her sheet shows the verified address and the same draft.
  await page.goto(`/searches/${search.id}?candidate=${id}`);
  const sheet = candidateSheet(page);
  await expect(sheet).toContainText("Verified work address");
  await expect(sheet.getByRole("region", { name: "Intro email to Maya Okafor" })).toBeVisible();
});

test("the Writer writes on LinkedIn when there's no address to find or the address fails verification", async ({ page, request }) => {
  const { account, search } = await onOutreach(page, request);
  const owen = await candidateId(request, account, search.id, "Owen Grant");
  const nina = await candidateId(request, account, search.id, "Nina Volkova");
  const people = peopleCard(page, "5 proposed people");
  await people.getByRole("checkbox", { name: "Select Owen Grant" }).click();
  await people.getByRole("checkbox", { name: "Select Nina Volkova" }).click();
  await people.getByRole("button", { name: "Approve selected" }).click();

  for (const name of ["Owen Grant", "Nina Volkova"]) {
    const card = draftIn(page, name);
    await expect(card).toBeVisible(WAIT);
    await expect(card).toContainText("you send it on LinkedIn");
    await expect(card.getByRole("button", { name: "Copy and open LinkedIn" })).toBeVisible();
  }
  for (const id of [owen, nina]) {
    const rows = await messagesOf(request, account, id);
    expect(rows.filter((m) => m.status === "draft").map((m) => m.channel)).toEqual(["linkedin"]);
  }

  // Nina's address is on file but failed verification, and her sheet says so.
  await page.goto(`/searches/${search.id}?candidate=${nina}`);
  await expect(candidateSheet(page)).toContainText("Address doesn't accept mail");
});

test("when the Writer can't draft, a notice offers Draft again, and asking again drafts the email", async ({ page, request }) => {
  const { account, search } = await onOutreach(page, request);
  const ravi = await candidateId(request, account, search.id, "Ravi Shah");
  const people = peopleCard(page, "5 proposed people");
  await people.getByRole("checkbox", { name: "Select Ravi Shah" }).click();
  await people.getByRole("button", { name: "Approve selected" }).click();

  // MillionVerifier can't check his address and there's no LinkedIn to write to instead.
  const notice = threadNotice(page, "Parley couldn't draft an intro for Ravi. Check how to reach them, then try again.");
  await expect(notice).toBeVisible(WAIT);
  await expect(notice).toHaveAttribute("data-need", "true");
  expect(await messagesOf(request, account, ravi)).toEqual([]);

  await notice.getByRole("button", { name: "Draft again" }).click();
  await expect(notice).toContainText("Resolved");
  await expect(notice.getByRole("button")).toHaveCount(0);

  // Asked again, the Writer drafts to the address it has: the send job checks it before it goes.
  const card = draftIn(page, "Ravi Shah");
  await expect(card).toBeVisible(WAIT);
  await expect(card).toHaveAccessibleName("Intro email to Ravi Shah");
  await expect(card).toContainText("To ravi.shah@unverifiable.quarrypay.example");
  await expect(card).toHaveAttribute("data-need", "true");
  const [draft] = await messagesOf(request, account, ravi);
  expect(draft).toMatchObject({ channel: "email", status: "draft" });
  await expect(card.getByTestId("draft-body")).toHaveText(draft!.body);

  // Approved, it waits while the address can't be checked, and nothing is sent.
  await card.getByRole("button", { name: "Approve and send" }).click();
  const held = await eventually(
    () => messagesOf(request, account, ravi),
    (rows) => rows[0]?.status === "approved" && new Date(rows[0].due_at!).getTime() > Date.now() + 5 * 60_000,
    WAIT.timeout,
  );
  await page.reload();
  await expect(draftIn(page, "Ravi Shah").getByTestId("draft-status")).toHaveText(
    `Approved. Parley couldn't check the address yet. Sends ${await sendsAt(page, held[0]!.due_at!)}.`,
  );
  expect((await outboxOf(request, account)).map((r) => r.candidate_id)).not.toContain(ravi);
});

test("an address at a domain that accepts anything is drafted to as risky", async ({ page, request }) => {
  const { account, search } = await onOutreach(page, request);
  const elena = await candidateId(request, account, search.id, "Elena Petrova");
  const people = peopleCard(page, "5 proposed people");
  await people.getByRole("checkbox", { name: "Select Elena Petrova" }).click();
  await people.getByRole("button", { name: "Approve selected" }).click();

  const card = draftIn(page, "Elena Petrova");
  await expect(card).toBeVisible(WAIT);
  await expect(card).toContainText("To elena.petrova@catchall.tallypay.example, found, may bounce");
  await expect(thread(page)).toContainText("Here's an intro for Elena. Their address is risky");
  await expect(card.getByRole("button", { name: "Approve and send" })).toBeEnabled();

  await page.goto(`/searches/${search.id}?candidate=${elena}`);
  await expect(candidateSheet(page)).toContainText("Found, may bounce");
  expect((await messagesOf(request, account, elena)).map((m) => m.channel)).toEqual(["email"]);
});

test("under Intros only, the follow-up after a sent intro is approved for its day", async ({ page, request }) => {
  const { account, search } = await onOutreach(page, request);
  const id = await candidateId(request, account, search.id, "Daniel Reyes");
  await page.goto("/settings");
  await page.getByRole("radio", { name: /Intros only/ }).click();
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." })).toBeVisible();

  await page.goto(`/searches/${search.id}`);
  await draftIn(page, "Daniel Reyes").getByRole("button", { name: "Approve and send" }).click();
  const rows = await eventually(
    () => messagesOf(request, account, id),
    (all) => all.some((m) => m.status === "sent") && all.some((m) => m.status === "approved"),
    WAIT.timeout,
  );
  const intro = rows.find((m) => m.status === "sent")!;
  const followUp = rows.find((m) => m.status === "approved")!;
  expect(followUp.subject).toBe("Re: Senior Backend Engineer, Payments at Northwind");
  // The payments sequence's follow-up is four days after the intro.
  expect(new Date(followUp.due_at!).getTime() - new Date(intro.sent_at!).getTime()).toBeGreaterThan(4 * 86_400_000 - 5_000);

  const card = thread(page).getByRole("region", { name: "Follow-up email to Daniel Reyes" });
  await expect(card).toBeVisible(WAIT);
  await expect(card.getByTestId("draft-status")).toHaveText(`Approved. Sends ${await sendsAt(page, followUp.due_at!)}.`);
  await expect(card).not.toHaveAttribute("data-need", "true");
  // Nothing more went: the follow-up waits for its day.
  expect((await outboxOf(request, account)).filter((r) => r.candidate_id === id).map((r) => r.message_id)).toEqual([intro.id]);
});

test("asking in the conversation for a shorter intro has the Writer redraft it", async ({ page, request }) => {
  const { account, search } = await onOutreach(page, request);
  const id = await candidateId(request, account, search.id, "Daniel Reyes");
  const before = (await messagesOf(request, account, id)).find((m) => m.status === "draft")!;

  await send(page, "Make Daniel's intro shorter");
  await expect(thread(page)).toContainText("I've asked the Writer for a new version of the message to Daniel. It will appear here in a minute.", WAIT);
  // The old draft is set aside, and the Writer's new one arrives in the thread.
  const rows = await eventually(
    () => messagesOf(request, account, id),
    (all) => all.some((m) => m.status === "draft" && m.id !== before.id),
    WAIT.timeout,
  );
  expect(rows.some((m) => m.id === before.id)).toBe(false);
  const fresh = rows.find((m) => m.status === "draft")!;
  expect(fresh.body).toBe("Hi Daniel,\n\nI'm hiring a Senior Backend Engineer, Payments at Northwind. Open to a short call?\n\nCasey");
  await expect(thread(page)).toContainText("Here's a new version of the intro for Daniel.", WAIT);
  const cards = draftIn(page, "Daniel Reyes");
  await expect(cards.last().getByTestId("draft-body")).toHaveText(fresh.body, WAIT);
  await expect(cards.last().getByTestId("draft-status")).toHaveText("Waiting for your approval");
  // After a reload, the Writer's first card and the Planner's reply both show the draft it set
  // aside, and the new one waits for approval.
  await page.reload();
  const after = draftIn(page, "Daniel Reyes");
  await expect(after).toHaveCount(3);
  await expect(after.nth(0).getByTestId("draft-status")).toHaveText("Discarded. Nothing was sent.");
  await expect(after.nth(1).getByTestId("draft-status")).toHaveText("Discarded. Nothing was sent.");
  await expect(after.nth(2).getByTestId("draft-status")).toHaveText("Waiting for your approval");
});
