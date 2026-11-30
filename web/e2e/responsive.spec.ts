import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  PROPOSED,
  candidateSheet,
  needsRefs,
  newAccount,
  onActiveSearch,
  openAs,
  openDemoAccounts,
  peopleCard,
  replyWithAnswer,
  reviewItems,
  send,
  signedInAt,
  thread,
  todayHeading,
  uniqueEmail,
} from "./helpers";

/* Every screen at phone width (390 by 844), on the real stack: nothing scrolls sideways, and the
   screen's main control can be reached and used. The sidebar drawer (shell.spec), the search
   thread and About this search (conversation.spec), the marketing page (marketing.spec) and the
   unsubscribe page (unsubscribe.spec) have their own phone tests. */

const PHONE = { width: 390, height: 844 };

test.beforeEach(async ({ page }) => {
  await page.setViewportSize(PHONE);
});

/** Nothing on the page is wider than the phone. */
async function expectNoSideScroll(page: Page): Promise<void> {
  const width = await page.evaluate(() => Math.max(document.documentElement.scrollWidth, document.body.scrollWidth));
  expect(width).toBeLessThanOrEqual(PHONE.width);
}

/** The element sits inside the phone's width. */
async function expectInsideWidth(locator: Locator): Promise<void> {
  const box = await locator.boundingBox();
  expect(box, "the element should be on screen").not.toBeNull();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(PHONE.width + 0.5);
}

test("Today on a phone: the question fits, and the composer sends", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new");
  const question = todayHeading(page, account.name);
  await expect(question).toBeVisible();
  await expectNoSideScroll(page);
  await expectInsideWidth(question);
  // 44px on a wide screen, 34px on a phone so the question wraps in two or three lines.
  expect(await question.evaluate((el) => getComputedStyle(el).fontSize)).toBe("34px");
  const box = page.getByLabel("Message Parley");
  await expect(box).toBeInViewport();
  await expectInsideWidth(box);

  await send(page, "What can you do?");
  await expect(thread(page).getByRole("article", { name: /, you$/ }).filter({ hasText: "What can you do?" })).toBeVisible();
  await expect(thread(page).getByRole("article", { name: /^Parley/ }).first()).toBeVisible();
  await expectNoSideScroll(page);
  await expect(page.getByLabel("Message Parley")).toBeInViewport();
});

test("Needs you on a phone: the tabs fit, J moves through the cards and A approves a person", async ({ page, request }) => {
  const account = await newAccount(request, "active");
  const total = (await needsRefs(request, account)).length;
  await openAs(page, account, "/needs");
  await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();
  await expect(reviewItems(page)).toHaveCount(total);
  await expectNoSideScroll(page);
  const tabs = page.getByRole("tablist", { name: "Kinds" });
  await expect(tabs).toBeVisible();
  await expectInsideWidth(tabs);

  await tabs.getByRole("tab", { name: /^People/ }).click();
  await expect(reviewItems(page).first().locator('[data-card="person"]')).toBeVisible();
  await page.keyboard.press("j");
  const focused = await page.evaluate(() => document.activeElement?.closest("[data-review-item]")?.getAttribute("data-review-item") ?? null);
  expect(focused).toMatch(/^person:/);
  const item = page.locator(`[data-review-item="${focused}"]`);
  await expect(item).toBeInViewport();
  await page.keyboard.press("a");
  await expect(item).toHaveAttribute("data-cleared", "true");
  await expect(page.getByTestId("needs-progress")).toHaveText(new RegExp(`^1 of \\d+ cleared$`));
  await expectNoSideScroll(page);
});

test("Settings on a phone: the fields fit and Save changes saves", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/settings");
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await expectNoSideScroll(page);
  const address = page.getByLabel("Postal address");
  await expectInsideWidth(address);
  await address.fill("100 King St W, Toronto ON");
  await expectInsideWidth(page.getByLabel("Write my summary of the day at"));
  // The save button at the foot of the page, reached by scrolling.
  const save = page.getByRole("button", { name: "Save changes" }).last();
  await save.scrollIntoViewIfNeeded();
  await expectInsideWidth(save);
  await save.click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." })).toBeVisible();
  await expectNoSideScroll(page);
});

test("Ground rules on a phone: the limit, quiet hours and hand-off fields fit, and Save changes saves", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/rules");
  await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
  await expectNoSideScroll(page);
  for (const label of ["Send at most", "Don't send between", "Time zone", "New hand-off rule"]) {
    const field = page.getByLabel(label);
    await field.scrollIntoViewIfNeeded();
    await expectInsideWidth(field);
  }
  await expectInsideWidth(page.getByLabel("and", { exact: true }));
  await page.getByLabel("Send at most").fill("25");
  await page.getByLabel("Don't send between").fill("20:00");
  await page.getByLabel("New hand-off rule").fill("asks about relocation");
  const add = page.getByRole("button", { name: "Add", exact: true });
  await expectInsideWidth(add);
  await add.click();
  const save = page.getByRole("button", { name: "Save changes" }).last();
  await save.scrollIntoViewIfNeeded();
  await expectInsideWidth(save);
  await save.click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Send at most")).toHaveValue("25");
  await expectNoSideScroll(page);
});

test("the candidate sheet covers the page on a phone, and Close returns to the thread", async ({ page, request }) => {
  await onActiveSearch(page, request);
  await expectNoSideScroll(page);
  const card = peopleCard(page).first();
  await card.getByRole("button", { name: PROPOSED[0], exact: true }).click();
  const sheet = candidateSheet(page);
  await expect(sheet.getByRole("heading", { name: PROPOSED[0], level: 2 })).toBeVisible();
  const box = await sheet.boundingBox();
  expect(box).toMatchObject({ x: 0, y: 0, width: PHONE.width, height: PHONE.height });
  await expectNoSideScroll(page);
  const close = sheet.getByRole("button", { name: "Close candidate" });
  await expect(close).toBeInViewport();
  await close.click();
  await expect(sheet).toHaveCount(0);
  await expect(peopleCard(page).first()).toBeVisible();
});

test("the candidate conversation on a phone: the person panel covers the letters and closes to them", async ({ page, request }) => {
  const { account, reply } = await replyWithAnswer(request);
  const name = reply.candidate.name;
  await openAs(page, account, `/candidates/${reply.candidate.id}`);
  const panel = page.getByRole("complementary", { name });
  await expect(panel).toBeVisible();
  await expectNoSideScroll(page);
  const box = await panel.boundingBox();
  expect(box?.width).toBeGreaterThan(380);
  await panel.getByRole("button", { name: "Close details" }).click();
  await expect(panel).toHaveCount(0);

  const letters = page.getByRole("list", { name: `Messages with ${name}` });
  await expect(letters).toBeVisible();
  await expectInsideWidth(letters);
  const waiting = page.getByRole("region", { name: "Waiting on you" });
  await waiting.scrollIntoViewIfNeeded();
  await expectInsideWidth(waiting.locator('[data-card="reply"]'));
  await expectNoSideScroll(page);
});

test("sign-up fits a phone, and creating an account lands on Today", async ({ page }) => {
  await page.goto("/signup");
  await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
  await expectNoSideScroll(page);
  await page.getByLabel("Name").fill("Riley Park");
  await page.getByLabel("Work email").fill(uniqueEmail("phone.signup"));
  await page.getByRole("button", { name: "Email me a code" }).click();
  await page.getByLabel("Code").fill("123456");
  const create = page.getByRole("button", { name: "Create account" });
  await expectInsideWidth(create);
  await create.click();
  await expect(todayHeading(page, "Riley Park")).toBeVisible();
  await expectNoSideScroll(page);
});

test("sign-in fits a phone, with the Sign in as list, and the form signs in", async ({ page }) => {
  await page.goto("/signin");
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
  await expectNoSideScroll(page);
  await openDemoAccounts(page);
  const demo = page.getByRole("region", { name: "Sign in as" });
  await demo.scrollIntoViewIfNeeded();
  await expectInsideWidth(demo);
  await page.getByLabel("Name").fill("Morgan Lee");
  await page.getByLabel("Work email").fill(uniqueEmail("phone.signin"));
  const submit = page.getByRole("button", { name: "Sign in", exact: true });
  await expectInsideWidth(submit);
  await submit.click();
  await expect(todayHeading(page, "Morgan Lee")).toBeVisible();
});
