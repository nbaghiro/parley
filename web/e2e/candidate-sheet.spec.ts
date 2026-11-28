import { expect, test } from "@playwright/test";

import { API_URL, apiGet, candidateSheet, expectSidebarCounts, needsOf, newAccount, onActiveSearch, openAs, PAYMENTS_TITLE, peopleCard, peopleIds, stageOf, type SearchSummary } from "./helpers";

/* The candidate sheet on the real stack (plan 3.3, M3): a name on the people card opens the
   person card in a sheet over the thread, at `?candidate=<id>`. Approve and Skip there change
   the stage and update the people card behind it, and "Move back to waiting" undoes either. A
   and S approve and skip, Escape and Back close it. */

const CARD = "2 proposed people";

test("a name opens the sheet with the evidence, career and reach, and Escape closes it", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);
  await peopleCard(page, CARD).getByRole("button", { name: "Maya Okafor" }).click();
  await expect(page).toHaveURL(new RegExp(`/searches/${search.id}\\?candidate=${ids["Maya Okafor"]}$`));

  const sheet = candidateSheet(page);
  await expect(sheet.getByRole("heading", { name: "Maya Okafor", level: 2 })).toBeVisible();
  await expect(sheet).toContainText("Staff Engineer, Payments at Lumen Pay");
  await expect(sheet.getByRole("img", { name: /^Fit \d+ of 100$/ })).toBeVisible();
  await expect(sheet.getByText("Waiting for your approval")).toBeVisible();
  const evidence = sheet.getByRole("region", { name: "Evidence by rubric line" });
  await expect(evidence.getByRole("listitem")).toHaveCount(4);
  await expect(evidence).toContainText("Payments or ledger experience");
  await expect(sheet.getByRole("region", { name: "Career" })).toContainText("Staff Engineer, Payments, Lumen Pay");
  const reach = sheet.getByRole("region", { name: "How to reach them" });
  await expect(reach.getByRole("link", { name: "Open profile" })).toHaveAttribute("href", "https://www.linkedin.com/in/maya-okafor");
  await expect(reach).toContainText("Not found yet.");

  await page.keyboard.press("Escape");
  await expect(sheet).toHaveCount(0);
  await expect(page).toHaveURL(new RegExp(`/searches/${search.id}$`));
  await expect(peopleCard(page, CARD)).toBeVisible();
});

test("approving in the sheet changes the stage and takes the person off the card behind it", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);
  const before = await needsOf(request, account, search.id);
  await expectSidebarCounts(page, search.id, before);
  await peopleCard(page, CARD).getByRole("button", { name: "Daniel Reyes" }).click();
  const sheet = candidateSheet(page);
  await sheet.getByRole("button", { name: "Approve" }).click();
  await expect(sheet.getByRole("status")).toHaveText("Approved Daniel Reyes.");
  await expect(sheet.getByText("Approved", { exact: true })).toBeVisible();
  await expect(sheet.getByRole("button", { name: "Approve" })).toHaveCount(0);
  expect(await stageOf(request, account, ids["Daniel Reyes"]!)).toBe("approved");

  await sheet.getByRole("button", { name: "Close candidate" }).click();
  await expect(sheet).toHaveCount(0);
  // The sidebar behind the sheet (hidden from assistive tech while the modal is open) followed
  // the approval: its counts dropped by one without a reload.
  await expectSidebarCounts(page, search.id, { search: before.search - 1, total: before.total - 1 });
  const card = peopleCard(page, "1 proposed person");
  await expect(card).toBeVisible();
  await expect(card).not.toContainText("Daniel Reyes");
});

test("A approves and S skips in the sheet, and Back closes it", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);
  await peopleCard(page, CARD).getByRole("button", { name: "Maya Okafor" }).click();
  const sheet = candidateSheet(page);
  await expect(sheet.getByRole("heading", { name: "Maya Okafor" })).toBeVisible();

  await page.keyboard.press("s");
  await expect(sheet.getByRole("status")).toHaveText("Skipped Maya Okafor.");
  expect(await stageOf(request, account, ids["Maya Okafor"]!)).toBe("skipped");
  // Skipped people can be approved again.
  await page.keyboard.press("a");
  await expect(sheet.getByRole("status")).toHaveText("Approved Maya Okafor.");
  expect(await stageOf(request, account, ids["Maya Okafor"]!)).toBe("approved");

  await page.goBack();
  await expect(sheet).toHaveCount(0);
  await expect(page).toHaveURL(new RegExp(`/searches/${search.id}$`));
});

test("the sheet opens from its address, says when a person can't be found, and shows load failures", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);

  // A reload with the sheet open keeps it open.
  await page.goto(`/searches/${search.id}?candidate=${ids["Maya Okafor"]}`);
  await expect(candidateSheet(page).getByRole("heading", { name: "Maya Okafor" })).toBeVisible();

  // A candidate that doesn't exist can't be found.
  await page.goto(`/searches/${search.id}?candidate=00000000-0000-7000-8000-000000000000`);
  const missing = candidateSheet(page);
  await expect(missing).toContainText("couldn't be found");
  await missing.getByRole("button", { name: "Close", exact: true }).click();
  await expect(missing).toHaveCount(0);

  // Neither can another recruiter's real candidate: the sheet reads the same, and nothing of
  // theirs reaches the page.
  const other = await newAccount(request, "active");
  const [theirSearch] = (await apiGet<SearchSummary[]>(request, other, "/api/searches")).filter((s) => s.title === PAYMENTS_TITLE && s.status === "live");
  const theirs = await peopleIds(request, other, theirSearch!.id);
  const foreignId = theirs["Maya Okafor"]!;
  expect(foreignId).not.toBe(ids["Maya Okafor"]);
  await page.goto(`/searches/${search.id}?candidate=${foreignId}`);
  const foreign = candidateSheet(page);
  await expect(foreign).toContainText("couldn't be found");
  await expect(foreign).not.toContainText("Lumen Pay");

  // Loading, then a failure with Try again.
  const asksForPerson = (url: URL) => url.pathname === "/api/cards" && url.searchParams.getAll("ref").includes(`person:candidate:${ids["Daniel Reyes"]}`);
  await page.route(asksForPerson, (route) => route.abort("connectionrefused"));
  await page.goto(`/searches/${search.id}?candidate=${ids["Daniel Reyes"]}`);
  const sheet = candidateSheet(page);
  await expect(sheet.getByRole("alert")).toBeVisible();
  await page.unroute(asksForPerson);
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(asksForPerson, async (route) => {
    await held;
    await route.continue();
  });
  await sheet.getByRole("button", { name: "Try again" }).click();
  await expect(sheet.getByText("Loading this person.")).toBeVisible();
  release();
  await expect(sheet.getByRole("heading", { name: "Daniel Reyes", level: 2 })).toBeVisible();
});

test("another recruiter's person and people cards read as not found, and their people can't be changed", async ({ request }) => {
  const mine = await newAccount(request, "active");
  const other = await newAccount(request, "active");
  const live = async (account: { token: string }) =>
    (await apiGet<SearchSummary[]>(request, account, "/api/searches")).find((s) => s.title === PAYMENTS_TITLE && s.status === "live")!;
  const theirSearch = await live(other);
  const theirs = await peopleIds(request, other, theirSearch.id);
  const foreignId = theirs["Maya Okafor"]!;
  const madeUp = "00000000-0000-7000-8000-000000000000";

  // The same answer for their candidate as for one that doesn't exist, through the ref the
  // sheet asks for and through a people card ref on their search.
  const asMine = (refs: string[]) =>
    apiGet<Record<string, unknown>[]>(request, mine, `/api/cards?${refs.map((r) => `ref=${encodeURIComponent(r)}`).join("&")}`);
  const [foreignPerson, missingPerson, foreignPeople, missingPeople] = await asMine([
    `person:candidate:${foreignId}`,
    `person:candidate:${madeUp}`,
    `people:search:${theirSearch.id}:proposed`,
    `people:search:${madeUp}:proposed`,
  ]);
  expect(foreignPerson).toMatchObject({ type: "unavailable", card_type: "person", reason: "not_found" });
  expect(foreignPeople).toMatchObject({ type: "unavailable", card_type: "people", reason: "not_found" });
  // Only the ref asked for is echoed back.
  const answer = (card: Record<string, unknown> | undefined) => ({ ...card, key: undefined, ref: undefined });
  expect(answer(foreignPerson)).toEqual(answer(missingPerson));
  expect(answer(foreignPeople)).toEqual(answer(missingPeople));
  expect(JSON.stringify([foreignPerson, foreignPeople])).not.toContain("Maya Okafor");

  // Approving their candidate through either card is refused as not found, and nothing changes.
  for (const [ref, args] of [
    [`person:candidate:${foreignId}`, {}],
    [`people:search:${theirSearch.id}:proposed`, { candidate_ids: [foreignId] }],
    [`people:search:${(await live(mine)).id}:proposed`, { candidate_ids: [foreignId] }],
  ] as const) {
    const act = await request.post(`${API_URL}/api/act`, {
      headers: { Authorization: `Bearer ${mine.token}` },
      data: { verb: "approve", ref, args },
    });
    expect(act.status(), `${ref}: ${await act.text()}`).toBe(404);
  }
  expect(await stageOf(request, other, foreignId)).toBe("new");
});

test("the sheet works over any page and follows the dark theme", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);
  await openAs(page, account, `/settings?candidate=${ids["Maya Okafor"]}`);
  const sheet = candidateSheet(page);
  await expect(sheet.getByRole("heading", { name: "Maya Okafor" })).toBeVisible();
  expect(await sheet.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgb(255, 255, 255)");
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
  expect(await sheet.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgb(27, 28, 31)");
  // A click on the scrim closes it.
  await page.mouse.click(40, 300);
  await expect(sheet).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
});

test("Move back to waiting undoes an approval and puts the person back on the card", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);
  await peopleCard(page, CARD).getByRole("button", { name: "Daniel Reyes" }).click();
  const sheet = candidateSheet(page);
  await sheet.getByRole("button", { name: "Approve" }).click();
  await expect(sheet.getByRole("status")).toHaveText("Approved Daniel Reyes.");

  const acted = page.waitForRequest((r) => r.method() === "POST" && new URL(r.url()).pathname === "/api/act");
  await sheet.getByRole("button", { name: "Move back to waiting" }).click();
  expect((await acted).postDataJSON()).toEqual({ verb: "undo", ref: `person:candidate:${ids["Daniel Reyes"]}`, args: {} });
  await expect(sheet.getByRole("status")).toHaveText("Moved Daniel Reyes back to waiting.");
  await expect(sheet.getByText("Waiting for your approval")).toBeVisible();
  await expect(sheet.getByRole("button", { name: "Move back to waiting" })).toHaveCount(0);
  await expect(sheet.getByRole("button", { name: "Approve" })).toBeVisible();
  expect(await stageOf(request, account, ids["Daniel Reyes"]!)).toBe("new");

  await sheet.getByRole("button", { name: "Close candidate" }).click();
  await expect(sheet).toHaveCount(0);
  await expect(peopleCard(page, CARD).getByRole("button", { name: "Daniel Reyes" })).toBeVisible();
});

test("a skip can be moved back too, and a closed search refuses the move", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  const ids = await peopleIds(request, account, search.id);
  await peopleCard(page, CARD).getByRole("button", { name: "Maya Okafor" }).click();
  const sheet = candidateSheet(page);
  await expect(sheet.getByRole("heading", { name: "Maya Okafor" })).toBeVisible();
  await page.keyboard.press("s");
  await expect(sheet.getByRole("status")).toHaveText("Skipped Maya Okafor.");
  await sheet.getByRole("button", { name: "Move back to waiting" }).click();
  await expect(sheet.getByRole("status")).toHaveText("Moved Maya Okafor back to waiting.");
  expect(await stageOf(request, account, ids["Maya Okafor"]!)).toBe("new");

  // Skip again, then close the search behind the open sheet: the move is refused with the reason.
  await page.keyboard.press("s");
  await expect(sheet.getByRole("status")).toHaveText("Skipped Maya Okafor.");
  const closed = await request.patch(`${API_URL}/api/searches/${search.id}`, {
    headers: { Authorization: `Bearer ${account.token}` },
    data: { status: "closed" },
  });
  expect(closed.ok(), await closed.text()).toBe(true);
  await sheet.getByRole("button", { name: "Move back to waiting" }).click();
  await expect(sheet.getByRole("alert")).toHaveText("This search is closed, so its people can't change.");
  expect(await stageOf(request, account, ids["Maya Okafor"]!)).toBe("skipped");

  // Opened fresh, the sheet of a closed search offers no moves at all.
  await page.reload();
  await expect(sheet.getByRole("heading", { name: "Maya Okafor" })).toBeVisible();
  await expect(sheet.getByRole("button", { name: "Move back to waiting" })).toHaveCount(0);
  await expect(sheet.getByRole("button", { name: "Approve" })).toHaveCount(0);
});
