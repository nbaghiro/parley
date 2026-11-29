import { expect, test } from "@playwright/test";

import {
  PAYMENTS_TITLE,
  apiGet,
  candidateId,
  draftCard,
  eventually,
  messagesOf,
  needsRefs,
  newAccount,
  openAs,
  outreachTomas,
  readReply,
  replyCard,
  replyData,
  replyWithAnswer,
  stageOf,
  type SearchSummary,
} from "./helpers";

/* The candidate conversation (M5) against the real API: a person's email and LinkedIn history
   as letters, the reply card for their latest reply, and the person panel. */

test("shows the history as letters, the open reply and the person panel", async ({ page, request }) => {
  const { account, reply } = await replyWithAnswer(request);
  await openAs(page, account, `/candidates/${reply.candidate.id}`);
  const name = reply.candidate.name;

  const letters = page.getByRole("list", { name: `Messages with ${name}` });
  await expect(letters).toBeVisible();
  // What went out reads as the recruiter's, written by the Writer; the reply as the candidate's.
  await expect(letters.locator('[data-letter="you"]').first()).toContainText("written by Writer, approved by you");
  await expect(letters.locator('[data-letter="them"]').last()).toBeVisible();

  const waiting = page.getByRole("region", { name: "Waiting on you" });
  await expect(replyCard(page, name).and(waiting.locator('[data-card="reply"]'))).toBeVisible();
  // The answer shows once, on the reply card, not again as a draft.
  await expect(waiting.locator('[data-card="draft"]').filter({ hasText: reply.answer!.body.split("\n")[0]! })).toHaveCount(0);
  // The reply card doesn't link to the page it's on.
  await expect(replyCard(page, name).getByRole("link", { name: "Open conversation" })).toHaveCount(0);

  const panel = page.getByRole("complementary", { name });
  await expect(panel).toBeVisible();
  await expect(panel.getByText(`Fit for ${PAYMENTS_TITLE}`)).toBeVisible();
  await expect(panel.getByRole("region", { name: "Contact" })).toBeVisible();

  // The chip closes and opens the panel; Escape closes it too, and it stays closed on reload.
  await page.getByRole("button", { name: new RegExp(`^${name}`), expanded: true }).click();
  await expect(panel).toHaveCount(0);
  await page.getByRole("button", { name: new RegExp(`^${name}`), expanded: false }).click();
  await expect(panel).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(panel).toHaveCount(0);
  await page.reload();
  await expect(letters).toBeVisible();
  await expect(panel).toHaveCount(0);

  await page.getByRole("link", { name: "Open search" }).click();
  await expect(page).toHaveURL(/\/searches\/[^/]+$/);
});

test("says when nothing has gone to someone yet", async ({ page, request }) => {
  const account = await newAccount(request, "active");
  const search = (await apiGet<SearchSummary[]>(request, account, "/api/searches")).find((s) => s.title === PAYMENTS_TITLE && s.status === "live")!;
  const maya = await candidateId(request, account, search.id, "Maya Okafor");
  await openAs(page, account, `/candidates/${maya}`);
  await expect(page.getByText("Nothing has gone to Maya yet.")).toBeVisible();
  await expect(page.getByRole("complementary", { name: "Maya Okafor" })).toBeVisible();
});

test("another recruiter's candidate, or a made-up id, reads as not found", async ({ page, request }) => {
  const mine = await newAccount(request, "active");
  const { reply } = await replyWithAnswer(request);
  await openAs(page, mine, `/candidates/${reply.candidate.id}`);
  await expect(page.getByRole("heading", { name: "Candidate not found" })).toBeVisible();
  await expect(page.getByText(reply.body as string)).toHaveCount(0);
  await page.goto("/candidates/0193a000-0000-7000-8000-000000000000");
  await expect(page.getByRole("heading", { name: "Candidate not found" })).toBeVisible();
  await page.getByRole("link", { name: "Go to Needs you" }).click();
  await expect(page).toHaveURL(/\/needs$/);
});

test("shows loading, then a failure with Try again", async ({ page, request }) => {
  const { account, reply } = await replyWithAnswer(request);
  const forThem = (url: URL) => url.pathname === "/api/messages" && url.searchParams.get("candidate") === reply.candidate.id;
  await page.route(forThem, (route) => route.abort("connectionrefused"));
  await openAs(page, account, `/candidates/${reply.candidate.id}`);
  await expect(page.getByRole("alert")).toContainText(/./);
  await page.unroute(forThem);

  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(forThem, async (route) => {
    await held;
    await route.continue();
  });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Loading the conversation.")).toBeVisible();
  release();
  await expect(page.getByRole("list", { name: `Messages with ${reply.candidate.name}` })).toBeVisible();
});

test("a conversation that moves between email and LinkedIn says where it switched", async ({ page, request }) => {
  // The replies account wrote to Leah by email, then on LinkedIn (marked sent by the recruiter),
  // then followed up by email (api/app/demo.py).
  const account = await newAccount(request, "replies");
  const search = (await apiGet<SearchSummary[]>(request, account, "/api/searches")).find((s) => s.status === "live")!;
  const leah = await candidateId(request, account, search.id, "Leah Park");
  await openAs(page, account, `/candidates/${leah}`);

  const letters = page.getByRole("list", { name: "Messages with Leah Park" });
  const articles = letters.locator("article");
  await expect(articles).toHaveCount(3);
  await expect(articles.nth(0)).toHaveAttribute("aria-label", /, Email, /);
  await expect(articles.nth(1)).toHaveAttribute("aria-label", /, LinkedIn, /);
  await expect(articles.nth(2)).toHaveAttribute("aria-label", /, Email, /);
  // The LinkedIn letter is labelled as such and has no subject line.
  await expect(articles.nth(1)).toContainText("LinkedIn");
  await expect(articles.nth(1)).toContainText("Happy to share more here if LinkedIn is easier.");
  await expect(articles.nth(1)).not.toContainText("Senior Backend Engineer, Payments at Northwind");

  const separators = letters.getByRole("separator");
  await expect(separators).toHaveText(["Switched to LinkedIn", "Switched to email"]);
  // Each separator sits just before the letter on the new channel.
  await expect(letters.locator("li").nth(1).getByRole("separator")).toHaveText("Switched to LinkedIn");
  await expect(letters.locator("li").nth(2).getByRole("separator")).toHaveText("Switched to email");
  await expect(letters.locator("li").nth(0).getByRole("separator")).toHaveCount(0);
});

test("the person panel shows loading, then a failure with Try again", async ({ page, request }) => {
  const { account, reply } = await replyWithAnswer(request);
  const key = `person:candidate:${reply.candidate.id}`;
  const forPerson = (url: URL) => url.pathname === "/api/cards" && url.searchParams.getAll("ref").includes(key);
  await page.route(forPerson, (route) => route.abort("connectionrefused"));
  await openAs(page, account, `/candidates/${reply.candidate.id}`);
  const panel = page.getByRole("complementary", { name: "Candidate" });
  await expect(panel.getByRole("alert")).toContainText(/./);
  // The letters still load: only the panel failed.
  await expect(page.getByRole("list", { name: /^Messages with / })).toBeVisible();
  await page.unroute(forPerson);

  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(forPerson, async (route) => {
    await held;
    await route.continue();
  });
  await panel.getByRole("button", { name: "Try again" }).click();
  await expect(panel.getByText("Loading this person.")).toBeVisible();
  release();
  const loaded = page.getByRole("complementary", { name: reply.candidate.name });
  await expect(loaded.getByText(`Fit for ${PAYMENTS_TITLE}`)).toBeVisible();
  await expect(loaded.getByRole("region", { name: "Contact" })).toBeVisible();
  await expect(loaded.getByRole("alert")).toHaveCount(0);
});

for (const scheme of ["light", "dark"] as const) {
  test(`the conversation follows a ${scheme} system theme, amber only on the reply waiting`, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: scheme });
    const { account, reply } = await replyWithAnswer(request);
    await openAs(page, account, `/candidates/${reply.candidate.id}`);
    const dark = scheme === "dark";

    const main = await page.locator("main").evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(main).toBe(dark ? "rgb(19, 20, 22)" : "rgb(255, 255, 255)");

    const waiting = page.getByRole("region", { name: "Waiting on you" });
    const card = waiting.locator('[data-card="reply"]');
    await expect(card).toHaveAttribute("data-need", "true");
    expect(await card.evaluate((el) => getComputedStyle(el).borderTopColor)).toBe(dark ? "rgb(90, 75, 34)" : "rgb(239, 223, 174)");

    // Letters sit on the card surface; theirs has the stronger border, the recruiter's the plain one.
    const letters = page.getByRole("list", { name: `Messages with ${reply.candidate.name}` });
    const theirs = letters.locator('[data-letter="them"]').last();
    const yours = letters.locator('[data-letter="you"]').first();
    const card_ = dark ? "rgb(27, 28, 31)" : "rgb(255, 255, 255)";
    expect(await theirs.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe(card_);
    expect(await theirs.evaluate((el) => getComputedStyle(el).borderTopColor)).toBe(dark ? "rgb(52, 53, 59)" : "rgb(222, 222, 218)");
    expect(await yours.evaluate((el) => getComputedStyle(el).borderTopColor)).toBe(dark ? "rgb(38, 39, 43)" : "rgb(233, 233, 230)");
    // Neither letter is amber: only what waits on the recruiter is.
    expect(await theirs.evaluate((el) => getComputedStyle(el).backgroundColor)).not.toBe(dark ? "rgb(58, 50, 28)" : "rgb(251, 243, 220)");

    const panel = page.getByRole("complementary", { name: reply.candidate.name });
    await expect(panel).toBeVisible();
    expect(await panel.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe(card_);
    expect(await panel.evaluate((el) => getComputedStyle(el).borderLeftColor)).toBe(dark ? "rgb(38, 39, 43)" : "rgb(233, 233, 230)");
  });
}

test("a draft under the letters is edited with E and Ctrl+Enter, approved with A, sent, and the panel keeps up", async ({ page, request }) => {
  // The outreach account has an intro to Daniel waiting for approval and no quiet hours, so an
  // approved email goes on the worker's next tick (api/app/demo.py).
  const account = await newAccount(request, "outreach");
  const search = (await apiGet<SearchSummary[]>(request, account, "/api/searches")).find((s) => s.status === "live")!;
  const daniel = await candidateId(request, account, search.id, "Daniel Reyes");
  const draft = (await messagesOf(request, account, daniel)).find((m) => m.status === "draft")!;
  await openAs(page, account, `/candidates/${daniel}`);

  const panel = page.getByRole("complementary", { name: "Daniel Reyes" });
  await expect(panel.getByRole("region", { name: "Contact" })).toContainText("Approved");
  const card = draftCard(page, "Daniel Reyes");
  await expect(card).toHaveAttribute("data-status", "draft");
  // Nothing has gone yet, so there are no letters above it.
  await expect(page.locator("[data-letter]")).toHaveCount(0);

  await card.focus();
  await page.keyboard.press("e");
  const form = card.getByRole("form", { name: "Edit draft" });
  const body = "Hi Daniel, your ledger services at Brightledger are close to what Northwind is building. Open to a short call?";
  await form.getByLabel("Message").fill(body);
  await form.getByLabel("Message").press("Control+Enter");
  await expect(card.getByRole("status")).toHaveText("Your changes are saved.");
  await expect(card.getByTestId("draft-body")).toHaveText(body);
  expect((await messagesOf(request, account, daniel)).find((m) => m.id === draft.id)).toMatchObject({ body, status: "draft" });

  await card.focus();
  await page.keyboard.press("a");
  await eventually(
    () => messagesOf(request, account, daniel),
    (rows) => rows.some((m) => m.id === draft.id && m.status === "sent"),
    20_000,
  );
  // The page reads the change on its own: the letter appears, the draft leaves, and the panel's
  // stage moves to contacted without a reload.
  const letters = page.getByRole("list", { name: "Messages with Daniel Reyes" });
  await expect(letters.locator('[data-letter="you"]')).toContainText(body, { timeout: 10_000 });
  await expect(panel.getByRole("region", { name: "Contact" })).toContainText("Contacted", { timeout: 10_000 });
  expect(await stageOf(request, account, daniel)).toBe("contacted");
  await expect(page.locator(`[data-card="draft"][data-status="draft"]`).filter({ hasText: body })).toHaveCount(0);
});

test("discarding a draft under the letters asks first, then leaves nothing waiting", async ({ page, request }) => {
  // Ines's intro in the outreach account can't go yet (she was written to from another search),
  // but it can be discarded.
  const account = await newAccount(request, "outreach");
  const search = (await apiGet<SearchSummary[]>(request, account, "/api/searches")).find((s) => s.status === "live")!;
  const ines = await candidateId(request, account, search.id, "Ines Moreau");
  const draft = (await messagesOf(request, account, ines)).find((m) => m.status === "draft")!;
  await openAs(page, account, `/candidates/${ines}`);

  const card = draftCard(page, "Ines Moreau");
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Discard" }).click();
  await expect(card).toContainText("Discard this draft? Nothing will be sent to Ines Moreau.");
  await card.getByRole("button", { name: "Discard", exact: true }).click();
  await eventually(
    () => messagesOf(request, account, ines),
    (rows) => !rows.some((m) => m.id === draft.id),
  );
  await expect(draftCard(page, "Ines Moreau")).toHaveCount(0, { timeout: 10_000 });
  await expect(page.getByText("Nothing has gone to Ines yet.")).toBeVisible();
  expect(await stageOf(request, account, ines)).toBe("approved");
});

test("a reply on LinkedIn is added from the conversation, stops the follow-up and gets a LinkedIn answer to mark sent", async ({ page, request, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const { account, tomas, followUp } = await outreachTomas(request);
  await openAs(page, account, `/candidates/${tomas}`);
  const panel = page.getByRole("complementary", { name: "Tomás Alvarez" });
  await expect(panel.getByRole("region", { name: "Contact" })).toContainText("Contacted");
  // The approved follow-up waits under the letters.
  const followUpCard = page.locator('[data-card="draft"]').filter({ hasText: "I wanted to follow up on my note" });
  await expect(followUpCard).toHaveAttribute("data-status", "approved");

  // Escape closes the form without adding anything; an empty reply is refused.
  await page.getByRole("button", { name: "Add a reply from LinkedIn" }).click();
  const form = page.getByRole("form", { name: "Add a reply from LinkedIn" });
  const box = form.getByLabel("What Tomás wrote on LinkedIn");
  await expect(box).toBeFocused();
  await box.press("Escape");
  await expect(form).toHaveCount(0);
  await page.getByRole("button", { name: "Add a reply from LinkedIn" }).click();
  await form.getByRole("button", { name: "Add reply" }).click();
  await expect(form.getByRole("alert")).toHaveText("Paste what Tomás wrote on LinkedIn.");

  const said = "Saw your note here. Is the role open to someone in Montreal?";
  await box.fill(said);
  await box.press("Control+Enter");
  await expect(page.getByRole("status").filter({ hasText: "Added. Follow-ups to Tomás have stopped" })).toBeVisible();

  // It reads as Tomás's LinkedIn letter, the follow-up is gone, and the panel says replied.
  const letters = page.getByRole("list", { name: "Messages with Tomás Alvarez" });
  const theirs = letters.locator('[data-letter="them"]');
  await expect(theirs).toHaveCount(1);
  await expect(theirs).toHaveAttribute("aria-label", /^Tomás Alvarez, LinkedIn, /);
  await expect(theirs).toContainText(said);
  await expect(followUpCard).toHaveCount(0, { timeout: 10_000 });
  await expect(panel.getByRole("region", { name: "Contact" })).toContainText("Replied");
  expect((await messagesOf(request, account, tomas)).some((m) => m.id === followUp.id)).toBe(false);
  expect(await stageOf(request, account, tomas)).toBe("replied");

  // The worker reads it and drafts the answer on LinkedIn; the reply card on the page picks it up.
  const reply = (await messagesOf(request, account, tomas)).find((m) => m.speaker === "candidate")!;
  const read = await readReply(request, account, reply.id, true);
  expect(read.channel).toBe("linkedin");
  expect(read.answer?.subject ?? "").toBe("");
  const card = replyCard(page, "Tomás Alvarez");
  await expect(card).toContainText("on LinkedIn");
  await expect(card.getByTestId("reply-answer")).toHaveText(read.answer!.body, { timeout: 10_000 });
  await expect(card.getByTestId("reply-status")).toHaveText("Copy the answer, send it to Tomás on LinkedIn, then mark it sent.");
  await expect(card.getByRole("button", { name: "Send answer" })).toHaveCount(0);
  await expect
    .poll(async () => (await needsRefs(request, account)).some((r) => r.key === `reply:message:${reply.id}`), { timeout: 10_000 })
    .toBe(true);

  await card.getByRole("button", { name: "Copy" }).click();
  await expect(card.getByRole("status")).toHaveText("Copied. Send it to Tomás on LinkedIn, then mark it sent.");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(read.answer!.body);

  await card.focus();
  await page.keyboard.press("a");
  await expect(card).toHaveAttribute("data-state", "answered");
  await expect(card.getByTestId("reply-status")).toHaveText(/^Answer marked sent on LinkedIn/);
  const after = await replyData(request, account, reply.id);
  expect(after.answer?.status).toBe("sent");
  expect((await needsRefs(request, account)).some((r) => r.key === `reply:message:${reply.id}`)).toBe(false);
});

test("someone nothing has gone to has no way to add a LinkedIn reply", async ({ page, request }) => {
  const account = await newAccount(request, "active");
  const search = (await apiGet<SearchSummary[]>(request, account, "/api/searches")).find((s) => s.title === PAYMENTS_TITLE && s.status === "live")!;
  const maya = await candidateId(request, account, search.id, "Maya Okafor");
  await openAs(page, account, `/candidates/${maya}`);
  await expect(page.getByText("Nothing has gone to Maya yet.")).toBeVisible();
  await expect(page.getByRole("complementary", { name: "Maya Okafor" }).getByRole("region", { name: "Contact" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Add a reply from LinkedIn" })).toHaveCount(0);
});
