import { expect, test } from "@playwright/test";

import { signedInAt } from "./helpers";

/* The card gallery (/dev/cards): every card type from fixtures in both themes, with each card's
   actions working on a local copy. */

const SECTIONS = [
  "Plan, draft",
  "Plan, live",
  "Plan, not ready",
  "File",
  "Notice, needs you",
  "Notice, error",
  "Notice, resolved",
  "People, proposed",
  "People, none waiting",
  "Person, proposed",
  "Person, contacted",
  "Notice, Gmail",
  "Notice, Draft again",
  "Draft, intro email",
  "Draft, approved",
  "Draft, held",
  "Draft, failed",
  "Draft, Gmail not connected",
  "Draft, LinkedIn note",
  "Draft, sent",
  "Reply, with an answer drafted",
  "Reply, handed to you",
  "Reply, answered",
  "Reply, opted out",
  "Needs you, waiting",
  "Needs you, nothing waiting",
  "Stats, one search",
  "Stats, every search",
  "Stats, nothing yet",
  "Unknown type",
];

test("the gallery shows every card in the light and dark themes", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/dev/cards");
  await expect(page.getByRole("heading", { name: "Cards", level: 1 })).toBeVisible();
  for (const name of SECTIONS) {
    const section = page.getByRole("region", { name, exact: true });
    await expect(section.getByRole("group", { name: `${name}, light` })).toBeVisible();
    await expect(section.getByRole("group", { name: `${name}, dark` })).toBeVisible();
  }
  const dark = page.getByRole("group", { name: "Plan, draft, dark" }).locator('[data-card="plan"]');
  const light = page.getByRole("group", { name: "Plan, draft, light" }).locator('[data-card="plan"]');
  expect(await dark.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgb(27, 28, 31)");
  expect(await light.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgb(255, 255, 255)");
  // Amber only for the notice that waits on the recruiter.
  const need = page.getByRole("group", { name: "Notice, needs you, light" }).locator('[data-card="notice"]');
  expect(await need.evaluate((el) => getComputedStyle(el).borderTopColor)).toBe("rgb(239, 223, 174)");
});

test("each card's actions work in the gallery", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/dev/cards");
  const plan = page.getByRole("group", { name: "Plan, draft, light" });
  await plan.getByRole("button", { name: "Edit objective" }).click();
  await plan.getByLabel("What this search should achieve").fill("Hire one engineer by January.");
  await plan.getByRole("button", { name: "Save" }).click();
  await expect(plan).toContainText("Hire one engineer by January.");
  await plan.getByRole("button", { name: "Start search" }).click();
  await expect(plan.getByText("Live", { exact: true })).toBeVisible();

  await expect(page.getByRole("group", { name: "Plan, not ready, light" }).getByRole("button", { name: "Start search" })).toBeDisabled();

  const file = page.getByRole("group", { name: "File, dark" });
  await file.getByRole("button", { name: "Open" }).click();
  await expect(file).toContainText("Build payout scheduling and reconciliation");

  const notice = page.getByRole("group", { name: "Notice, needs you, light" });
  await notice.getByRole("button", { name: "Try again" }).click();
  await expect(notice.getByText("Resolved")).toBeVisible();

  const unknown = page.getByRole("group", { name: "Unknown type, light" });
  await expect(unknown.getByText("This card can't be shown here yet.")).toBeVisible();
  await unknown.getByRole("link", { name: "timeline" }).click();
  await expect(page).toHaveURL(/\/searches\/fixture-draft$/);
  await expect(page.getByRole("heading", { name: "Search not found" })).toBeVisible();
});

test("the people and person cards' actions work in the gallery, and a name opens the sheet", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/dev/cards");
  const people = page.getByRole("group", { name: "People, proposed, light" });
  await people.getByRole("checkbox", { name: "Select Maya Okafor" }).click();
  await people.getByRole("button", { name: "Approve selected" }).click();
  await expect(people.getByRole("status")).toHaveText("Approved 1 person.");
  await expect(people.getByRole("region", { name: "5 proposed people" })).toBeVisible();
  await people.getByRole("button", { name: "Select all" }).click();
  await people.getByRole("button", { name: "Skip selected" }).click();
  await expect(people.getByRole("status")).toHaveText("Skipped 3 people.");

  const dark = page.getByRole("group", { name: "People, proposed, dark" });
  await dark.getByRole("button", { name: "Daniel Reyes" }).click();
  const sheet = page.getByRole("dialog", { name: "Candidate" });
  await expect(sheet.getByRole("heading", { name: "Daniel Reyes", level: 2 })).toBeVisible();
  await page.keyboard.press("a");
  await expect(sheet.getByRole("status")).toHaveText("Approved Daniel Reyes.");
  await page.keyboard.press("Escape");
  await expect(sheet).toHaveCount(0);

  const person = page.getByRole("group", { name: "Person, proposed, light" });
  await person.getByRole("button", { name: "Skip" }).click();
  await expect(person.getByText("Skipped", { exact: true })).toBeVisible();
  await expect(page.getByRole("group", { name: "Person, contacted, light" }).getByRole("button", { name: "Approve" })).toHaveCount(0);
  // Amber only while someone waits on the recruiter.
  const waiting = page.getByRole("group", { name: "People, proposed, dark" }).locator('[data-card="people"]');
  expect(await waiting.evaluate((el) => getComputedStyle(el).borderTopColor)).toBe("rgb(90, 75, 34)");
  const none = page.getByRole("group", { name: "People, none waiting, light" }).locator('[data-card="people"]');
  expect(await none.evaluate((el) => getComputedStyle(el).borderTopColor)).toBe("rgb(233, 233, 230)");
});

test("the draft cards' actions work in the gallery", async ({ page, request, context }) => {
  await signedInAt(page, request, "new", "/dev/cards");

  const intro = page.getByRole("group", { name: "Draft, intro email, light" });
  const card = intro.getByRole("region", { name: "Intro email to Maya Okafor" });
  expect(await card.evaluate((el) => getComputedStyle(el).borderTopColor)).toBe("rgb(239, 223, 174)");
  await card.focus();
  await page.keyboard.press("e");
  await card.getByLabel("Message").fill("Hi Maya, a shorter note.");
  await card.getByLabel("Message").press("Control+Enter");
  await expect(card.getByTestId("draft-body")).toHaveText("Hi Maya, a shorter note.");
  await card.focus();
  await page.keyboard.press("a");
  await expect(card.getByTestId("draft-status")).toHaveText(/^Approved\. Sends at /);
  expect(await card.evaluate((el) => getComputedStyle(el).borderTopColor)).toBe("rgb(233, 233, 230)");

  const approved = page.getByRole("group", { name: "Draft, approved, dark" });
  await approved.getByRole("button", { name: "Discard" }).click();
  await approved.getByRole("button", { name: "Discard", exact: true }).click();
  await expect(approved.getByTestId("draft-status")).toHaveText("Discarded. Nothing was sent.");

  await expect(page.getByRole("group", { name: "Draft, Gmail not connected, light" }).getByRole("button", { name: "Approve and send" })).toBeDisabled();
  await expect(page.getByRole("group", { name: "Draft, sent, light" }).getByRole("button")).toHaveCount(0);

  // Held by quiet hours: approved, not amber, and it says why it's waiting.
  const held = page.getByRole("group", { name: "Draft, held, light" }).locator('[data-card="draft"]');
  await expect(held.getByTestId("draft-status")).toHaveText(/^Approved\. It's within your quiet hours\. Sends /);
  await expect(held).not.toHaveAttribute("data-need", "true");

  // Failed: amber, the reason in red, and Approve and send hands it back to the worker.
  const failed = page.getByRole("group", { name: "Draft, failed, light" }).locator('[data-card="draft"]');
  await expect(failed).toHaveAttribute("data-need", "true");
  await expect(failed.getByTestId("draft-status")).toHaveText("Gmail didn't take it: Gmail answered 503.");
  await expect(failed.getByTestId("draft-status")).toHaveClass(/text-bad/);
  await failed.getByRole("button", { name: "Approve and send" }).click();
  await expect(failed.getByTestId("draft-status")).toHaveText(/^Approved\. Sends at /);
  await expect(failed).not.toHaveAttribute("data-need", "true");

  // The Writer's notice: Draft again resolves it.
  const again = page.getByRole("group", { name: "Notice, Draft again, light" }).locator('[data-card="notice"]');
  await expect(again).toContainText("Parley couldn't draft an intro for Ravi. Check how to reach them, then try again.");
  await again.getByRole("button", { name: "Draft again" }).click();
  await expect(again).toContainText("Resolved");
  await expect(again.getByRole("button")).toHaveCount(0);

  // LinkedIn: the note goes on the clipboard and the profile opens in a new tab, which never
  // reaches LinkedIn here.
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await context.route(/linkedin\.com/, (route) => route.fulfill({ status: 200, contentType: "text/html", body: "<title>LinkedIn</title>" }));
  const note = page.getByRole("group", { name: "Draft, LinkedIn note, light" });
  await expect(note.getByRole("button", { name: "Approve and send" })).toHaveCount(0);
  const popup = page.waitForEvent("popup");
  await note.getByRole("button", { name: "Copy and open LinkedIn" }).click();
  expect((await popup).url()).toBe("https://www.linkedin.com/in/daniel-reyes-fixture");
  await expect(note.getByRole("status")).toHaveText("The note is copied. Paste it into LinkedIn, send it, then mark it sent here.");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("Hi Daniel, I recruit for Northwind's payments team.");
  await note.getByRole("button", { name: "I sent it" }).click();
  await expect(note.getByRole("status")).toHaveText("Marked sent. Daniel Reyes is now contacted.");
  await expect(note.getByTestId("draft-status")).toHaveText(/^Marked sent/);
});

test("the Gmail notice's fix goes through the real connect flow and comes back to the page", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new", "/dev/cards");
  const notice = page.getByRole("group", { name: "Notice, Gmail, light" });
  const start = page.waitForResponse((r) => r.url().includes("/api/connections/gmail/start"));
  await notice.getByRole("button", { name: "Reconnect Gmail" }).click();
  expect(new URL((await start).url()).searchParams.get("return_to")).toBe("/dev/cards");
  await expect(page).toHaveURL(/\/dev\/cards$/, { timeout: 15_000 });
  await expect(page.getByRole("status").filter({ hasText: "Gmail is connected." })).toBeVisible();
  await page.getByRole("button", { name: "Dismiss" }).first().click();
  await expect(page.getByRole("status").filter({ hasText: "Gmail is connected." })).toHaveCount(0);
  const connections = await (await request.get(`${process.env.E2E_API_URL ?? "http://localhost:8033"}/api/connections`, { headers: { Authorization: `Bearer ${account.token}` } })).json();
  expect((connections as { provider: string; status: string }[]).find((c) => c.provider === "gmail")?.status).toBe("ok");
});

test("the reply card's actions work in the gallery", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/dev/cards");
  const reply = page.getByRole("group", { name: "Reply, with an answer drafted, light" });
  const card = reply.getByRole("region", { name: "Fatima Haddad replied" });
  await expect(card).toHaveAttribute("data-need", "true");
  await card.getByRole("button", { name: "Edit" }).click();
  await card.getByRole("textbox", { name: "Answer", exact: true }).fill("Happy to explain on a call. Does Tuesday work?");
  await card.getByRole("textbox", { name: "Answer", exact: true }).press("Control+Enter");
  await expect(card.getByTestId("reply-answer")).toHaveText("Happy to explain on a call. Does Tuesday work?");
  await card.getByRole("button", { name: "Send answer" }).click();
  await expect(card.getByTestId("reply-status")).toHaveText(/^Approved\. Sends at /);
  await expect(card).not.toHaveAttribute("data-need", "true");

  const dark = page.getByRole("group", { name: "Reply, with an answer drafted, dark" }).getByRole("region", { name: "Fatima Haddad replied" });
  await dark.getByRole("button", { name: "Take over" }).click();
  await dark.getByRole("button", { name: "Take over" }).last().click();
  await expect(dark.getByTestId("reply-status")).toHaveText(/^You took over\./);

  const handoff = page.getByRole("group", { name: "Reply, handed to you, light" }).getByRole("region", { name: "Hannah Lee replied" });
  await expect(handoff.getByTestId("reply-status")).toHaveText("Handed to you because Hannah asks about pay.");
  await handoff.getByRole("button", { name: "Not now" }).click();
  await expect(handoff.getByTestId("reply-status")).toHaveText("Marked not now. Parley won't follow up with Hannah.");
});

test("the needs card's Start review and Open go to Needs you, amber only while something waits", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/dev/cards");
  const waiting = page.getByRole("group", { name: "Needs you, waiting, light" }).getByRole("region", { name: "Needs you" });
  await expect(waiting).toHaveAttribute("data-need", "true");
  expect(await waiting.evaluate((el) => getComputedStyle(el).borderTopColor)).toBe("rgb(239, 223, 174)");
  const dark = page.getByRole("group", { name: "Needs you, waiting, dark" }).getByRole("region", { name: "Needs you" });
  expect(await dark.evaluate((el) => getComputedStyle(el).borderTopColor)).toBe("rgb(90, 75, 34)");
  const quiet = page.getByRole("group", { name: "Needs you, nothing waiting, light" }).getByRole("region", { name: "Needs you" });
  await expect(quiet).not.toHaveAttribute("data-need", "true");
  await expect(quiet.getByRole("button", { name: "Start review" })).toHaveCount(0);

  await expect(waiting.locator("[data-need-line]")).toHaveCount(5);
  await waiting.getByRole("button", { name: "Open reply to answer" }).click();
  await expect(page).toHaveURL(/\/needs\?tab=replies$/);
  await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();

  await page.goBack();
  await page.getByRole("group", { name: "Needs you, waiting, dark" }).getByRole("button", { name: "Start review" }).click();
  await expect(page).toHaveURL(/\/needs$/);
});

test("the stats card draws the funnel and trend, and a search's row opens it", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/dev/cards");
  const one = page.getByRole("group", { name: "Stats, one search, light" }).getByRole("region", { name: "Pipeline" });
  await expect(one.getByText("29% reply rate")).toBeVisible();
  await expect(one.getByRole("list", { name: "Funnel" }).getByRole("listitem")).toHaveCount(6);
  await expect(one.getByRole("img", { name: "12 replies in the last 12 days" })).toBeVisible();
  // Stats never wait on the recruiter.
  await expect(one).not.toHaveAttribute("data-need", "true");

  await expect(page.getByRole("group", { name: "Stats, nothing yet, dark" })).toContainText("Nothing to count yet.");

  const all = page.getByRole("group", { name: "Stats, every search, dark" }).getByRole("region", { name: "Pipeline" });
  const rows = all.getByRole("row");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(2).getByText("Paused")).toBeVisible();
  await rows.nth(1).getByRole("link", { name: "Senior Backend Engineer, Payments" }).click();
  await expect(page).toHaveURL(/\/searches\/fixture-live$/);
});
