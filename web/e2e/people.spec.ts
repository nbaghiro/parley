import { expect, test } from "@playwright/test";

import {
  API_URL,
  PROPOSED,
  candidateSheet,
  eventually,
  expectSidebarCounts,
  needsOf,
  onActiveSearch,
  peopleCard,
  peopleIds,
  stageChanges,
  stageOf,
  thread,
} from "./helpers";

/* The people card on the real stack (plan 5, M3): the active demo account's live Payments search
   has a Sourcer message with the proposed people. Approving and skipping go through
   POST /api/act, change the candidates' stages, and take them off the card; the search's count in
   the sidebar and the Needs you badge follow on screen without a reload. Undo on the status line
   moves the same people back. Each decision writes one stage.changed row to the activity log,
   read back through GET /api/log. Keyboard: J and K (or the arrows) move, X or Space selects,
   Enter or O opens the sheet, and A or S approve or skip the selection, or the focused person
   when nobody is selected. On a closed search the card is for reading only. */

const CARD = "2 proposed people";

test("the card lists each proposed person with a fit score and a reason", async ({ page, request }) => {
  await onActiveSearch(page, request);
  const card = peopleCard(page, CARD);
  await expect(card).toBeVisible();
  // Amber while people wait on the recruiter.
  expect(await card.evaluate((el) => el.getAttribute("data-need"))).toBe("true");
  const rows = card.getByRole("listitem");
  await expect(rows).toHaveCount(2);
  for (const name of PROPOSED) {
    const row = card.getByRole("listitem").filter({ hasText: name });
    await expect(row.getByLabel(/^Fit \d+ of 100$/)).toBeVisible();
    await expect(row.getByRole("checkbox", { name: `Select ${name}` })).toHaveAttribute("aria-checked", "false");
  }
  await expect(card.getByText("Staff Engineer, Payments at Lumen Pay · 9 yrs · Toronto")).toBeVisible();
  await expect(card.getByRole("button", { name: "Approve selected" })).toBeDisabled();
  await expect(card.getByRole("button", { name: "Skip selected" })).toBeDisabled();
  await expect(card.getByText("0 selected")).toBeVisible();
});

test("approving one person changes their stage, takes them off the card and lowers the count", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);
  const before = await needsOf(request, account, search.id);
  await expectSidebarCounts(page, search.id, before);
  const card = peopleCard(page, CARD);

  await card.getByRole("checkbox", { name: "Select Maya Okafor" }).click();
  await expect(card.getByText("1 selected")).toBeVisible();
  const act = page.waitForResponse((r) => r.url().endsWith("/api/act") && r.request().method() === "POST");
  await card.getByRole("button", { name: "Approve selected" }).click();
  const response = await act;
  expect(response.status()).toBe(200);
  expect(response.request().postDataJSON()).toMatchObject({ verb: "approve", ref: `people:search:${search.id}:proposed`, args: { candidate_ids: [ids["Maya Okafor"]] } });

  const after = peopleCard(page, "1 proposed person");
  await expect(after.getByRole("status")).toHaveText("Approved 1 person.");
  await expect(after.getByRole("listitem")).toHaveCount(1);
  await expect(after).not.toContainText("Maya Okafor");
  expect(await stageOf(request, account, ids["Maya Okafor"]!)).toBe("approved");
  // The decision is in the log, once, and only for her.
  expect(await stageChanges(request, account, ids["Maya Okafor"]!)).toEqual([{ from: "new", to: "approved", actor: "user" }]);
  expect(await stageChanges(request, account, ids["Daniel Reyes"]!)).toEqual([]);
  // The sidebar's count for the search and the Needs you badge drop by one, on screen.
  await expectSidebarCounts(page, search.id, { search: before.search - 1, total: before.total - 1 });
  expect(await needsOf(request, account, search.id)).toEqual({ search: before.search - 1, total: before.total - 1 });

  // It stays that way after a reload.
  await page.reload();
  await expect(peopleCard(page, "1 proposed person")).toBeVisible();
  await expect(peopleCard(page, "1 proposed person")).not.toContainText("Maya Okafor");
});

test("select all and skip clears the card, and the empty state says so", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);
  const before = await needsOf(request, account, search.id);
  const card = peopleCard(page, CARD);

  await card.getByRole("button", { name: "Select all" }).click();
  await expect(card.getByText("2 selected")).toBeVisible();
  await card.getByRole("button", { name: "Clear selection" }).click();
  await expect(card.getByText("0 selected")).toBeVisible();
  await card.getByRole("button", { name: "Select all" }).click();
  await card.getByRole("button", { name: "Skip selected" }).click();

  const empty = peopleCard(page, "0 proposed people");
  await expect(empty.getByRole("status")).toHaveText("Skipped 2 people.");
  await expect(empty).toContainText("No one is waiting for your approval.");
  expect(await empty.evaluate((el) => el.getAttribute("data-need"))).toBeNull();
  await expect(empty.getByRole("button", { name: "Approve selected" })).toHaveCount(0);
  for (const name of PROPOSED) {
    expect(await stageOf(request, account, ids[name]!)).toBe("skipped");
    expect(await stageChanges(request, account, ids[name]!)).toEqual([{ from: "new", to: "skipped", actor: "user" }]);
  }
  await expectSidebarCounts(page, search.id, { search: before.search - 2, total: before.total - 2 });
});

test("Undo on the status line moves the people just approved back onto the card", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);
  const before = await needsOf(request, account, search.id);
  const card = peopleCard(page, CARD);

  await card.getByRole("button", { name: "Select all" }).click();
  await card.getByRole("button", { name: "Approve selected" }).click();
  const empty = peopleCard(page, "0 proposed people");
  await expect(empty.getByRole("status")).toHaveText("Approved 2 people.");
  for (const name of PROPOSED) expect(await stageOf(request, account, ids[name]!)).toBe("approved");
  await expectSidebarCounts(page, search.id, { search: before.search - 2, total: before.total - 2 });

  const act = page.waitForResponse((r) => r.url().endsWith("/api/act") && r.request().method() === "POST");
  await empty.getByRole("button", { name: "Undo" }).click();
  const response = await act;
  expect(response.status()).toBe(200);
  expect(response.request().postDataJSON()).toMatchObject({
    verb: "undo",
    ref: `people:search:${search.id}:proposed`,
    args: { candidate_ids: expect.arrayContaining(PROPOSED.map((name) => ids[name])) },
  });

  const back = peopleCard(page, CARD);
  await expect(back.getByRole("status")).toHaveText("Moved 2 people back to waiting.");
  await expect(back.getByRole("button", { name: "Undo" })).toHaveCount(0);
  await expect(back.getByRole("listitem")).toHaveCount(2);
  for (const name of PROPOSED) {
    await expect(back.getByRole("button", { name, exact: true })).toBeVisible();
    expect(await stageOf(request, account, ids[name]!)).toBe("new");
  }
  await expectSidebarCounts(page, search.id, before);

  // Skipping offers Undo too.
  await back.getByRole("checkbox", { name: "Select Daniel Reyes" }).click();
  await back.getByRole("button", { name: "Skip selected" }).click();
  const one = peopleCard(page, "1 proposed person");
  await expect(one.getByRole("status")).toHaveText("Skipped 1 person.");
  await one.getByRole("button", { name: "Undo" }).click();
  await expect(peopleCard(page, CARD).getByRole("status")).toHaveText("Moved 1 person back to waiting.");
  expect(await stageOf(request, account, ids["Daniel Reyes"]!)).toBe("new");

  // Every decision and every undo is in the log, in order, one row each.
  expect(await stageChanges(request, account, ids["Maya Okafor"]!)).toEqual([
    { from: "new", to: "approved", actor: "user" },
    { from: "approved", to: "new", actor: "user" },
  ]);
  expect(await stageChanges(request, account, ids["Daniel Reyes"]!)).toEqual([
    { from: "new", to: "approved", actor: "user" },
    { from: "approved", to: "new", actor: "user" },
    { from: "new", to: "skipped", actor: "user" },
    { from: "skipped", to: "new", actor: "user" },
  ]);
});

test("J, K and X move and select, and Enter opens the person", async ({ page, request }) => {
  await onActiveSearch(page, request);
  const card = peopleCard(page, CARD);
  const rows = card.getByRole("listitem");
  await rows.first().focus();
  await page.keyboard.press("j");
  await expect(rows.nth(1)).toBeFocused();
  await page.keyboard.press("k");
  await expect(rows.nth(0)).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(rows.nth(1)).toBeFocused();
  await page.keyboard.press("x");
  await expect(card.getByText("1 selected")).toBeVisible();
  await page.keyboard.press("Space");
  await expect(card.getByText("0 selected")).toBeVisible();
  const name = (await rows.nth(1).getAttribute("aria-label"))!.split(",")[0]!;
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\?candidate=/);
  await expect(page.getByRole("dialog", { name: "Candidate" }).getByRole("heading", { name, level: 2 })).toBeVisible();
});

test("A approves the focused person, and the count drops", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);
  const before = await needsOf(request, account, search.id);
  const card = peopleCard(page, CARD);
  const rows = card.getByRole("listitem");
  await rows.first().focus();
  const name = (await rows.first().getAttribute("aria-label"))!.split(",")[0]!;

  const act = page.waitForResponse((r) => r.url().endsWith("/api/act") && r.request().method() === "POST");
  await page.keyboard.press("a");
  const response = await act;
  expect(response.status()).toBe(200);
  expect(response.request().postDataJSON()).toMatchObject({ verb: "approve", args: { candidate_ids: [ids[name]] } });

  await eventually(() => stageOf(request, account, ids[name]!), (stage) => stage === "approved");
  const after = peopleCard(page, "1 proposed person");
  await expect(after.getByRole("status")).toHaveText("Approved 1 person.");
  await expect(after).not.toContainText(name);
  // Focus stays in the list, on the person who moved up.
  await expect(after.getByRole("listitem").first()).toBeFocused();
  await expectSidebarCounts(page, search.id, { search: before.search - 1, total: before.total - 1 });
});

test("X selects two people and S skips them both", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);
  const before = await needsOf(request, account, search.id);
  const card = peopleCard(page, CARD);
  const rows = card.getByRole("listitem");
  await rows.first().focus();
  await page.keyboard.press("x");
  await page.keyboard.press("j");
  await page.keyboard.press("x");
  await expect(card.getByText("2 selected")).toBeVisible();

  const act = page.waitForResponse((r) => r.url().endsWith("/api/act") && r.request().method() === "POST");
  await page.keyboard.press("s");
  const response = await act;
  expect(response.request().postDataJSON()).toMatchObject({
    verb: "skip",
    args: { candidate_ids: expect.arrayContaining(PROPOSED.map((n) => ids[n])) },
  });
  for (const name of PROPOSED) await eventually(() => stageOf(request, account, ids[name]!), (stage) => stage === "skipped");
  await expect(peopleCard(page, "0 proposed people").getByRole("status")).toHaveText("Skipped 2 people.");
  await expectSidebarCounts(page, search.id, { search: before.search - 2, total: before.total - 2 });
});

test("O opens the focused person, and the up arrow moves back", async ({ page, request }) => {
  await onActiveSearch(page, request);
  const card = peopleCard(page, CARD);
  const rows = card.getByRole("listitem");
  await rows.first().focus();
  await page.keyboard.press("ArrowDown");
  await expect(rows.nth(1)).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await expect(rows.nth(0)).toBeFocused();
  // The up arrow stops at the top.
  await page.keyboard.press("ArrowUp");
  await expect(rows.nth(0)).toBeFocused();

  const name = (await rows.nth(0).getAttribute("aria-label"))!.split(",")[0]!;
  await page.keyboard.press("o");
  await expect(page).toHaveURL(/\?candidate=/);
  await expect(candidateSheet(page).getByRole("heading", { name, level: 2 })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(candidateSheet(page)).toHaveCount(0);
});

test("on a closed search the card is for reading: A does nothing and there's nothing to select", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);
  const closed = await request.patch(`${API_URL}/api/searches/${search.id}`, {
    headers: { Authorization: `Bearer ${account.token}` },
    data: { status: "closed" },
  });
  expect(closed.ok(), await closed.text()).toBe(true);
  await page.reload();

  const card = peopleCard(page, CARD);
  await expect(card).toBeVisible();
  await expect(card.getByText("This search is closed, so its people can't change.")).toBeVisible();
  expect(await card.evaluate((el) => el.getAttribute("data-need"))).toBeNull();
  await expect(card.getByRole("checkbox")).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Approve selected" })).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Select all" })).toHaveCount(0);

  const acts: string[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/api/act")) acts.push(r.url());
  });
  const rows = card.getByRole("listitem");
  await rows.first().focus();
  await page.keyboard.press("x");
  await page.keyboard.press("a");
  await page.keyboard.press("s");
  await expect(card.getByRole("listitem")).toHaveCount(2);
  expect(acts).toEqual([]);
  for (const name of PROPOSED) expect(await stageOf(request, account, ids[name]!)).toBe("new");
  // People still open from a closed search.
  await page.keyboard.press("Enter");
  await expect(candidateSheet(page)).toBeVisible();
});

test("a refused action is shown on the card and nothing changes", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);
  const card = peopleCard(page, CARD);
  // Close the search behind the open card, so the real API refuses the next decision.
  const closed = await request.patch(`${API_URL}/api/searches/${search.id}`, {
    headers: { Authorization: `Bearer ${account.token}` },
    data: { status: "closed" },
  });
  expect(closed.ok(), await closed.text()).toBe(true);
  await card.getByRole("checkbox", { name: "Select Maya Okafor" }).click();
  const act = page.waitForResponse((r) => r.url().endsWith("/api/act") && r.request().method() === "POST");
  await card.getByRole("button", { name: "Approve selected" }).click();
  expect((await act).status()).toBe(409);
  await expect(card.getByRole("alert")).toHaveText("This search is closed, so its people can't change.");
  await expect(card.getByRole("listitem")).toHaveCount(2);
  expect(await stageOf(request, account, ids["Maya Okafor"]!)).toBe("new");
  // The selection is kept after a refusal.
  await expect(card.getByText("1 selected")).toBeVisible();
});

test("the card shows a loading state and a failure with Try again", async ({ page, request }) => {
  const { search } = await onActiveSearch(page, request);
  const key = `people:search:${search.id}:proposed`;
  const asksForPeople = (url: URL) => url.pathname === "/api/cards" && url.searchParams.getAll("ref").includes(key);
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(asksForPeople, async (route) => {
    await held;
    await route.continue();
  });
  await page.reload();
  await expect(thread(page).locator('[data-card-loading="people"]')).toBeVisible();
  release();
  await expect(peopleCard(page, CARD)).toBeVisible();
  await page.unroute(asksForPeople);

  await page.route(asksForPeople, (route) => route.abort("connectionrefused"));
  await page.reload();
  // Every card in the same request fails with it (the plan card, and the reply cards further
  // down); Try again on each loads them again.
  const failed = thread(page).getByRole("region", { name: "Card failed to load" });
  await expect(failed.first().getByRole("alert")).toBeVisible();
  await page.unroute(asksForPeople);
  while ((await failed.count()) > 0) {
    await failed.first().getByRole("button", { name: "Try again" }).click();
  }
  await expect(peopleCard(page, CARD)).toBeVisible();
});

test("the card follows the dark theme", async ({ page, request }) => {
  await onActiveSearch(page, request);
  const card = peopleCard(page, CARD);
  expect(await card.evaluate((el) => getComputedStyle(el).borderTopColor)).toBe("rgb(239, 223, 174)");
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
  expect(await card.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgb(27, 28, 31)");
  expect(await card.evaluate((el) => getComputedStyle(el).borderTopColor)).toBe("rgb(90, 75, 34)");
});
