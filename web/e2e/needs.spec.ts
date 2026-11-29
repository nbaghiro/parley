import { expect, test, type Page } from "@playwright/test";

import {
  candidateSheet,
  eventually,
  reconnectGmailWith,
  todayHeading,
  messagesOf,
  needsRefs,
  newAccount,
  openAs,
  reviewItems,
  sidebar,
  signedInAt,
  stageOf,
  apiGet,
  type SearchSummary,
} from "./helpers";

/* Needs you (M5) against the real API: every card waiting on the recruiter across searches,
   with tabs, progress and J/K/A keyboard review. The active and outreach demo accounts have
   people to approve, drafts and replies waiting (api/app/demo.py). */

/** The key of the review item that holds focus, or null. */
async function focusedItem(page: Page): Promise<string | null> {
  return page.evaluate(() => document.activeElement?.closest("[data-review-item]")?.getAttribute("data-review-item") ?? null);
}

/** Presses J until the focused item's key starts with `prefix` and its card matches `label`. */
async function moveTo(page: Page, match: (key: string, label: string) => boolean): Promise<string> {
  const total = await reviewItems(page).count();
  for (let i = 0; i < total + 1; i++) {
    await page.keyboard.press("j");
    const key = (await focusedItem(page)) ?? "";
    const label = await page.evaluate(() => document.activeElement?.closest("[data-card]")?.getAttribute("aria-label") ?? document.activeElement?.getAttribute("aria-label") ?? "");
    if (match(key, label)) return key;
  }
  throw new Error("no matching card in the review list");
}

test("lists everything waiting, with the search each card is from, tabs and progress", async ({ page, request }) => {
  const account = await newAccount(request, "active");
  const refs = await needsRefs(request, account);
  expect(refs.length).toBeGreaterThan(0);
  await openAs(page, account, "/needs");

  await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();
  await expect(reviewItems(page)).toHaveCount(refs.length);
  await expect(page.getByTestId("needs-progress")).toHaveText(`0 of ${refs.length} cleared`);
  await expect(sidebar(page).getByRole("link", { name: /Needs you/ })).toHaveAttribute("aria-current", "page");

  const tabs = page.getByRole("tablist", { name: "Kinds" });
  await expect(tabs.getByRole("tab", { name: /^All/ })).toHaveAttribute("aria-selected", "true");
  for (const kind of ["Replies", "People", "Messages", "Handed to you"]) await expect(tabs.getByRole("tab", { name: new RegExp(`^${kind}`) })).toBeVisible();

  // Replies come first; a draft names the search it's from.
  await expect(reviewItems(page).first()).toHaveAttribute("data-review-item", /^reply:/);
  const draft = reviewItems(page).filter({ has: page.locator('[data-card="draft"]') }).first();
  await expect(draft.getByRole("link", { name: "Senior Backend Engineer, Payments" })).toBeVisible();

  await tabs.getByRole("tab", { name: /^Messages/ }).click();
  await expect(reviewItems(page).locator('[data-card="draft"]').first()).toBeVisible();
  await expect(reviewItems(page).locator('[data-card="reply"]')).toHaveCount(0);
  await tabs.getByRole("tab", { name: /^Replies/ }).click();
  await expect(reviewItems(page).locator('[data-card="draft"]')).toHaveCount(0);
  await expect(reviewItems(page).locator('[data-card="reply"]').first()).toBeVisible();
});

test("J and K move between cards, A approves the focused draft and the next card takes focus", async ({ page, request }) => {
  const account = await newAccount(request, "outreach");
  const total = (await needsRefs(request, account)).length;
  await openAs(page, account, "/needs");
  await expect(reviewItems(page)).toHaveCount(total);
  await expect(page.locator('[data-card="draft"]').first()).toBeVisible();

  await page.keyboard.press("j");
  const first = await focusedItem(page);
  expect(first).toBe(await reviewItems(page).first().getAttribute("data-review-item"));
  await page.keyboard.press("j");
  expect(await focusedItem(page)).not.toBe(first);
  await page.keyboard.press("k");
  expect(await focusedItem(page)).toBe(first);

  const key = await moveTo(page, (k, label) => k.startsWith("draft:") && label === "Intro email to Daniel Reyes");
  await page.keyboard.press("a");
  const item = page.locator(`[data-review-item="${key}"]`);
  // No quiet hours on this account, so the worker may have sent it already.
  await expect(item.locator('[data-card="draft"]')).toHaveAttribute("data-status", /^(approved|sent)$/);
  await expect(item).toHaveAttribute("data-cleared", "true");
  await expect(item.getByText("Done")).toBeVisible();
  await expect(page.getByTestId("needs-progress")).toHaveText(`1 of ${total} cleared`);
  // Focus moved on to a card still waiting.
  await expect.poll(() => focusedItem(page)).not.toBe(key);
  expect(await focusedItem(page)).not.toBeNull();

  const id = key.split(":")[2]!;
  const searches = await apiGet<SearchSummary[]>(request, account, "/api/searches");
  expect(searches.length).toBeGreaterThan(0);
  const draftData = (await apiGet<Record<string, unknown>[]>(request, account, `/api/cards?ref=${encodeURIComponent(key)}`))[0]!;
  const candidateId = (draftData.candidate as { id: string }).id;
  expect(["approved", "sent"]).toContain((await messagesOf(request, account, candidateId)).find((m) => m.id === id)?.status);
});

test("E opens the focused draft's editor and Escape closes it", async ({ page, request }) => {
  await signedInAt(page, request, "outreach", "/needs");
  await expect(page.locator('[data-card="draft"]').first()).toBeVisible();
  await moveTo(page, (k) => k.startsWith("draft:"));
  await page.keyboard.press("e");
  const form = page.getByRole("form", { name: "Edit draft" });
  await expect(form).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(form).toHaveCount(0);
});

test("A approves the focused person, S skips the next, and O opens the sheet", async ({ page, request }) => {
  const account = await newAccount(request, "active");
  await openAs(page, account, "/needs");
  await page.getByRole("tablist", { name: "Kinds" }).getByRole("tab", { name: /^People/ }).click();
  const people = reviewItems(page).locator('[data-card="person"]');
  await expect(people.first()).toBeVisible();
  const before = await people.count();
  expect(before).toBeGreaterThan(1);

  await page.keyboard.press("j");
  const firstKey = (await focusedItem(page))!;
  expect(firstKey).toMatch(/^person:candidate:/);
  await page.keyboard.press("a");
  const firstId = firstKey.split(":")[2]!;
  await expect.poll(() => stageOf(request, account, firstId)).toBe("approved");
  await expect(page.locator(`[data-review-item="${firstKey}"]`)).toHaveAttribute("data-cleared", "true");
  // The next person waiting takes focus.
  await expect.poll(() => focusedItem(page)).not.toBe(firstKey);
  const nextKey = (await focusedItem(page))!;
  expect(nextKey).toMatch(/^person:candidate:/);

  await page.keyboard.press("o");
  await expect(candidateSheet(page)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(candidateSheet(page)).toHaveCount(0);

  await page.locator(`[data-review-item="${nextKey}"] [data-card="person"]`).focus();
  await page.keyboard.press("s");
  await expect.poll(() => stageOf(request, account, nextKey.split(":")[2]!)).toBe("skipped");
  await expect(page.getByTestId("needs-progress")).toHaveText(/^2 of \d+ cleared$/);
});

test("says when nothing needs the recruiter", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/needs");
  await expect(page.getByText("Nothing needs you right now.")).toBeVisible();
  await expect(page.getByText("When Parley proposes people, drafts a message or gets a reply, it waits here for you.")).toBeVisible();
  await page.getByRole("link", { name: "Go to Today" }).click();
  await expect(page).toHaveURL(/\/$/);
});

test("shows loading, then a failure with Try again", async ({ page, request }) => {
  const account = await newAccount(request, "active");
  await page.route("**/api/needs", (route) => route.abort("connectionrefused"));
  await openAs(page, account, "/needs");
  await expect(page.getByRole("alert")).toBeVisible();
  await page.unroute("**/api/needs");

  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/needs", async (route) => {
    await held;
    await route.continue();
  });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Loading what needs you.")).toBeVisible();
  release();
  await expect(reviewItems(page).first()).toBeVisible();
});

for (const scheme of ["light", "dark"] as const) {
  test(`Needs you follows a ${scheme} system theme, amber only on what's waiting`, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await signedInAt(page, request, "active", "/needs");
    const reply = page.locator('[data-card="reply"][data-need="true"]').first();
    await expect(reply).toBeVisible();
    const border = await reply.evaluate((el) => getComputedStyle(el).borderTopColor);
    expect(border).toBe(scheme === "dark" ? "rgb(90, 75, 34)" : "rgb(239, 223, 174)");
    const background = await page.locator("main").evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(background).toBe(scheme === "dark" ? "rgb(19, 20, 22)" : "rgb(255, 255, 255)");
  });
}

test("Handed to you lists the people handed over, and A marks the focused one done", async ({ page, request }) => {
  // The replies account has Maya, handed over because she asked about pay (api/app/demo.py).
  const account = await newAccount(request, "replies");
  const handed = (await needsRefs(request, account)).filter((r) => r.type === "person");
  expect(handed).toHaveLength(1);
  const key = handed[0]!.key;
  const before = (await needsRefs(request, account)).length;
  await openAs(page, account, "/needs");

  const tabs = page.getByRole("tablist", { name: "Kinds" });
  await expect(tabs.getByRole("tab", { name: /^Handed to you/ })).toContainText("1");
  await tabs.getByRole("tab", { name: /^Handed to you/ }).click();
  await expect(reviewItems(page)).toHaveCount(1);
  const card = page.locator(`[data-review-item="${key}"] [data-card="person"]`);
  await expect(card).toHaveAttribute("aria-label", "Candidate: Maya Okafor");
  await expect(card).toHaveAttribute("data-need", "true");
  await expect(card.getByRole("button", { name: "Mark done" })).toBeVisible();
  await expect(card).toHaveAttribute("aria-keyshortcuts", "A O");

  await page.keyboard.press("j");
  expect(await focusedItem(page)).toBe(key);
  await page.keyboard.press("a");
  await expect(page.locator(`[data-review-item="${key}"]`)).toHaveAttribute("data-cleared", "true");
  await expect(card.getByRole("button", { name: "Mark done" })).toHaveCount(0);
  await expect(card).not.toHaveAttribute("data-need", "true");
  await expect(tabs.getByRole("tab", { name: /^Handed to you/ })).toContainText("0");
  await expect(page.getByTestId("needs-progress")).toHaveText(`1 of ${before} cleared`);

  // It stays off the list, and Maya stays handed to the recruiter.
  expect((await needsRefs(request, account)).some((r) => r.key === key)).toBe(false);
  expect(await stageOf(request, account, key.split(":")[2]!)).toBe("handed_off");
  await expect(sidebar(page).getByRole("link", { name: /Needs you/ })).toHaveText(new RegExp(`^Needs you\\s*${before - 1}$`));
});

test("a check that belongs to no search counts in the sidebar, on Today and on Needs you", async ({ page, request }) => {
  // A new recruiter with no searches connects Gmail with a grant Google then stops honouring:
  // the mail job's first read fails and asks to reconnect, with no search to post it in.
  const account = await signedInAt(page, request, "new", "/settings");
  await reconnectGmailWith(page, "fake-gmail-revoked");
  await eventually(
    () => needsRefs(request, account),
    (refs) => refs.some((r) => r.type === "notice"),
    20_000,
  );
  const total = (await needsRefs(request, account)).length;
  expect(total).toBe(1);

  await page.goto("/");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await expect(sidebar(page).getByRole("link", { name: /Needs you/ })).toHaveText(/^Needs you\s*1$/);
  const today = page.getByRole("region", { name: "Needs you" });
  await expect(today.getByText("1 item", { exact: true })).toBeVisible();
  await expect(today).toContainText("quick check");
  await today.getByRole("button", { name: "Open quick check" }).click();
  await expect(page).toHaveURL(/\/needs\?tab=checks$/);
  const notice = reviewItems(page).locator('[data-card="notice"]');
  await expect(notice).toContainText("Gmail stopped accepting Parley's access, so Parley can't read replies.");
  await expect(page.getByTestId("needs-progress")).toHaveText("0 of 1 cleared");
  await expect(sidebar(page).getByRole("link", { name: /Needs you/ })).toHaveText(/^Needs you\s*1$/);
});
