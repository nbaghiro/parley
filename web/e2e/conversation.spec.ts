import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { expect, test, type Page } from "@playwright/test";

import {
  API_URL,
  JOB_DESCRIPTION,
  JOB_TITLE,
  createSearch,
  firstSearch,
  newAccount,
  onDraftSearch,
  openAs,
  apiGet,
  onActiveSearch,
  peopleCard,
  planCard,
  searchesOf,
  type SearchSummary,
  send,
  signedInAt,
  thread,
} from "./helpers";

/* A search's conversation on the real stack (POST /api/messages streaming from FakeLLM's
   Planner): the thread, sending with Enter and the button, changing the plan from chat, the
   streaming state, notices for errors and limits with Try again and Dismiss, keyboard shortcuts,
   About this search, a closed search, and the empty, loading, failed and not-found states. */

const TITLE = "Senior Backend Engineer, Payments";

function fileWith(name: string, contents: string): string {
  const dir = mkdtempSync(join(tmpdir(), "parley-e2e-"));
  const path = join(dir, name);
  writeFileSync(path, contents);
  return path;
}

test("the thread shows the description, Parley's reply and the plan card", async ({ page, request }) => {
  await onDraftSearch(page, request);
  const log = thread(page);
  await expect(log.getByRole("separator").first()).toBeVisible();
  await expect(log.getByRole("article", { name: /, you$/ }).first()).toContainText("Senior Backend Engineer");
  const parley = log.getByRole("article", { name: "Parley, Planner" }).first();
  await expect(parley).toContainText("Here's the plan. Change anything before I start.");
  await expect(parley.getByRole("region", { name: `Plan: ${TITLE}` })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(TITLE);
});

test("changing the plan from chat updates every plan card in the thread", async ({ page, request }) => {
  await onDraftSearch(page, request);
  await send(page, "Set the bar to 85");
  const log = thread(page);
  // The recruiter's message and Parley's reply, then the composer is free again.
  await expect(log.getByText("Set the bar to 85")).toBeVisible();
  await expect(log.getByText("Done. I updated the line section.")).toBeVisible();
  await expect(page.getByLabel("Message Parley")).toHaveValue("");
  const cards = planCard(page, TITLE);
  await expect(cards).toHaveCount(2);
  for (const card of await cards.all()) {
    await expect(card.getByRole("region", { name: "Fit line" })).toContainText("People scoring 85 or above are proposed to you.");
  }

  await send(page, "Change the location to Vancouver");
  await expect(log.getByText("Done. I updated the role section.")).toBeVisible();
  await expect(cards.first().getByRole("region", { name: "Role", exact: true })).toContainText("Vancouver");
});

test("Enter sends, Shift+Enter adds a line, the button sends, and / focuses the composer", async ({ page, request }) => {
  await onDraftSearch(page, request);
  const box = page.getByLabel("Message Parley");
  const sendButton = page.getByRole("button", { name: "Send" });
  await expect(sendButton).toBeDisabled();

  await page.locator("body").click({ position: { x: 5, y: 300 } });
  await page.keyboard.press("/");
  await expect(box).toBeFocused();
  await box.pressSequentially("What is in the");
  await box.press("Shift+Enter");
  await box.pressSequentially("plan?");
  await expect(box).toHaveValue("What is in the\nplan?");
  await sendButton.click();
  // FakeLLM's Planner shows the plan card again when asked about the plan.
  await expect(thread(page).getByText("Here's the plan.", { exact: true })).toBeVisible();
  await expect(planCard(page, TITLE)).toHaveCount(2);
  await expect(box).toHaveValue("");

  // A suggestion chip fills the box rather than sending.
  await page.getByRole("button", { name: "Raise the fit line to 85" }).click();
  await expect(box).toHaveValue("Raise the fit line to 85");
});

test("while Parley works the composer waits and a status shows", async ({ page, request }) => {
  await onDraftSearch(page, request);
  await send(page, "simulate a slow reply, then tell me about the plan");
  const reply = thread(page).locator('article[aria-busy="true"]');
  await expect(reply).toBeVisible();
  await expect(reply.getByRole("status")).toBeVisible();
  await expect(page.getByRole("button", { name: "Send" })).toBeDisabled();
  await expect(thread(page).getByText("Sending")).toBeVisible();
  await expect(reply).toHaveCount(0, { timeout: 15_000 });
  await expect(thread(page).getByText("Here's the plan.", { exact: true })).toBeVisible();
});

test("a failed reply becomes a notice; Try again resends the message", async ({ page, request }) => {
  await onDraftSearch(page, request);
  await send(page, "simulate an error please");
  const notices = thread(page).locator('[data-card="notice"]');
  await expect(notices).toHaveCount(1);
  const first = notices.first();
  await expect(first).toHaveAttribute("data-need", "true");
  const resend = page.waitForRequest((r) => r.url().endsWith("/api/messages") && r.method() === "POST");
  await first.getByRole("button", { name: "Try again" }).click();
  const body = (await resend).postDataJSON() as { body: string };
  expect(body.body).toBe("simulate an error please");
  await expect(first.getByText("Resolved")).toBeVisible();
  // The message fails again on purpose, so a second notice arrives.
  await expect(notices).toHaveCount(2);
  await notices.nth(1).getByRole("button", { name: "Dismiss" }).click();
  await expect(notices.nth(1).getByText("Resolved")).toBeVisible();
  await page.reload();
  await expect(thread(page).locator('[data-card="notice"]').getByText("Resolved")).toHaveCount(2);
});

test("hitting the daily limit shows a warning without a retry, and Dismiss resolves it", async ({ page, request }) => {
  await onDraftSearch(page, request);
  await send(page, "simulate the daily limit");
  const notice = thread(page).locator('[data-card="notice"]');
  await expect(notice).toHaveCount(1);
  await expect(notice).toContainText(
    "Parley has used today's allowance for this search, so it will pick up again tomorrow. Your plan and messages are saved.",
  );
  await expect(notice).toHaveAttribute("data-need", "true");
  // Amber edge (--hl-line) and the warning icon colour, not the error red.
  await expect(notice).toHaveCSS("border-top-color", "rgb(239, 223, 174)");
  await expect(notice.locator(".text-warn")).toHaveCount(1);
  await expect(notice.getByRole("button", { name: "Try again" })).toHaveCount(0);
  await notice.getByRole("button", { name: "Dismiss" }).click();
  await expect(notice.getByText("Resolved")).toBeVisible();
  await expect(notice).not.toHaveAttribute("data-need", "true");
  await page.reload();
  await expect(thread(page).locator('[data-card="notice"]').getByText("Resolved")).toBeVisible();
});

test("About this search opens from the chip and closes with its button and Escape", async ({ page, request }) => {
  await onDraftSearch(page, request);
  const chip = page.getByRole("button", { name: new RegExp(TITLE) }).first();
  await expect(chip).toHaveAttribute("aria-expanded", "false");
  await chip.click();
  const panel = page.getByRole("complementary", { name: "About this search" });
  await expect(panel).toBeVisible();
  await expect(chip).toHaveAttribute("aria-expanded", "true");
  await expect(panel.getByRole("region", { name: "Objective" })).toContainText("Hire one engineer to own the ledger and payouts services this quarter.");
  await expect(panel.getByRole("region", { name: "Scoring rubric" })).toContainText("Payments or ledger experience");
  await expect(panel.getByRole("region", { name: "Sequence" })).toContainText("2 touches over 4 days");
  await panel.getByRole("button", { name: "Close details" }).click();
  await expect(panel).toHaveCount(0);

  // It stays open across a reload, and Escape closes it.
  await chip.click();
  await page.reload();
  await expect(panel).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(panel).toHaveCount(0);
});

test("a new search with no messages invites the description", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  const search = await createSearch(request, account);
  await openAs(page, account, `/searches/${search.id}`);
  await expect(page.getByText("Nothing here yet.")).toBeVisible();
  await expect(page.getByPlaceholder("Reply to adjust the plan")).toBeVisible();
  await expect(page.getByRole("button", { name: /New search.*Draft/ })).toBeVisible();
  // FakeLLM's Planner asks for the description when it doesn't have one.
  await send(page, "Hello");
  await expect(thread(page).getByText(/Paste the job description or attach it/)).toBeVisible();
});

test("when the thread can't be loaded the page says so and Try again recovers", async ({ page, request }) => {
  const account = await newAccount(request, "drafting");
  const list = await request.get(`${API_URL}/api/searches`, { headers: { Authorization: `Bearer ${account.token}` } });
  const [search] = (await list.json()) as { id: string }[];
  // The real stack can't fail one route on demand, so the first thread request is answered
  // with a server error and the rest reach the API.
  let failed = false;
  await page.route(
    (url) => url.pathname === "/api/messages",
    async (route) => {
      if (failed) return route.continue();
      failed = true;
      return route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" });
    },
  );
  await openAs(page, account, `/searches/${search!.id}`);
  await expect(page.getByRole("alert")).toHaveText("The conversation couldn't be loaded.");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(planCard(page, TITLE)).toBeVisible();
});

test("a card that fails to load says so and loads on Try again", async ({ page, request }) => {
  const account = await newAccount(request, "drafting");
  const list = await request.get(`${API_URL}/api/searches`, { headers: { Authorization: `Bearer ${account.token}` } });
  const [search] = (await list.json()) as { id: string }[];
  let failed = false;
  await page.route(
    (url) => url.pathname === "/api/cards",
    async (route) => {
      if (failed) return route.continue();
      failed = true;
      return route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" });
    },
  );
  await openAs(page, account, `/searches/${search!.id}`);
  const broken = page.getByRole("region", { name: "Card failed to load" });
  await expect(broken.getByRole("alert")).toHaveText("This card couldn't be loaded.");
  await broken.getByRole("button", { name: "Try again" }).click();
  await expect(planCard(page, TITLE)).toBeVisible();
});

test("a card loads with a placeholder first", async ({ page, request }) => {
  const account = await newAccount(request, "drafting");
  const list = await request.get(`${API_URL}/api/searches`, { headers: { Authorization: `Bearer ${account.token}` } });
  const [search] = (await list.json()) as { id: string }[];
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(
    (url) => url.pathname === "/api/cards",
    async (route) => {
      await held;
      await route.continue();
    },
  );
  await openAs(page, account, `/searches/${search!.id}`);
  await expect(page.getByRole("region", { name: "Loading a card" })).toBeVisible();
  release();
  await expect(planCard(page, TITLE)).toBeVisible();
  await expect(page.getByRole("region", { name: "Loading a card" })).toHaveCount(0);
});

test("another recruiter's search reads as not found", async ({ page, request }) => {
  const other = await newAccount(request, "drafting");
  const list = await request.get(`${API_URL}/api/searches`, { headers: { Authorization: `Bearer ${other.token}` } });
  const [theirs] = (await list.json()) as { id: string }[];
  await signedInAt(page, request, "new", `/searches/${theirs!.id}`);
  await expect(page.getByRole("heading", { name: "Search not found" })).toBeVisible();
  await page.getByRole("link", { name: "Go to Today" }).click();
  await expect(page).toHaveURL(/\/$/);
});

test("on a phone the thread and composer fit, and About this search covers the page", async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await onDraftSearch(page, request);
  const width = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(width).toBeLessThanOrEqual(390);
  await page.getByRole("button", { name: new RegExp(TITLE) }).first().click();
  const panel = page.getByRole("complementary", { name: "About this search" });
  const box = await panel.boundingBox();
  expect(box?.width).toBeGreaterThan(380);
  await page.keyboard.press("Escape");
  await expect(panel).toHaveCount(0);
});

/* ---------- paging, failures, attachments, notices and status on the real stack ---------- */

function notes(n: number): string[] {
  return Array.from({ length: n }, (_, i) => `Note ${String(i + 1).padStart(2, "0")}`);
}

test("a long thread opens on its newest page and loads earlier messages on request", async ({ page, request }) => {
  // 26 exchanges are 52 messages, two more than the API's page of 50 (api/app/routes/messages.py).
  const account = await newAccount(request, "new");
  const search = await createSearch(request, account);
  const all = notes(26);
  for (const body of all) {
    const posted = await request.post(`${API_URL}/api/messages`, {
      headers: { Authorization: `Bearer ${account.token}` },
      data: { search_id: search.id, body },
    });
    expect(posted.ok(), await posted.text()).toBe(true);
  }

  await openAs(page, account, `/searches/${search.id}`);
  const log = thread(page);
  const mine = log.getByRole("article", { name: /, you$/ });
  await expect(log.getByText("Note 26", { exact: true })).toBeVisible();
  await expect(mine).toHaveCount(25);
  await expect(log.getByText("Note 02", { exact: true })).toHaveCount(1);
  await expect(log.getByText("Note 01", { exact: true })).toHaveCount(0);

  // The first try fails, and the second is held to show the loading label.
  let attempts = 0;
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(
    (url) => url.pathname === "/api/messages" && url.searchParams.has("before"),
    async (route) => {
      attempts += 1;
      if (attempts === 1) return route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" });
      await held;
      return route.continue();
    },
  );
  const more = log.getByRole("button", { name: "Show earlier messages" });
  await more.click();
  await expect(log.getByRole("alert")).toHaveText("Earlier messages couldn't be loaded.");
  await expect(log.getByText("Note 01", { exact: true })).toHaveCount(0);

  await more.click();
  await expect(log.getByRole("button", { name: "Loading earlier messages" })).toBeVisible();
  await expect(log.getByRole("alert")).toHaveCount(0);
  release();
  await expect(log.getByText("Note 01", { exact: true })).toBeVisible();
  // Every message once, oldest at the top, and nothing more to load.
  await expect(mine).toHaveCount(26);
  for (const body of all) await expect(log.getByText(body, { exact: true })).toHaveCount(1);
  const order = await mine.evaluateAll((els) => els.map((el) => el.querySelector("div")?.textContent ?? ""));
  expect(order).toEqual(all);
  await expect(log.getByRole("button", { name: /earlier messages/ })).toHaveCount(0);
});

test("a message the API refuses stays in the box and sends on the next try", async ({ page, request }) => {
  await onDraftSearch(page, request);
  let refused = false;
  await page.route(
    (url) => url.pathname === "/api/messages",
    (route) => {
      if (route.request().method() !== "POST" || refused) return route.continue();
      refused = true;
      return route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" });
    },
  );
  const box = page.getByLabel("Message Parley");
  await send(page, "What is in the plan?");
  await expect(page.getByRole("alert")).toHaveText("Your message couldn't be sent. Try again.");
  await expect(box).toHaveValue("What is in the plan?");
  await expect(thread(page).getByText("What is in the plan?")).toHaveCount(0);

  await box.press("Enter");
  await expect(thread(page).getByText("What is in the plan?")).toBeVisible();
  await expect(thread(page).getByText("Here's the plan.", { exact: true })).toBeVisible();
  await expect(box).toHaveValue("");
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("a reply whose stream breaks says so, and the message was saved", async ({ page, request }) => {
  await onDraftSearch(page, request);
  // The request reaches the real API, which stores the message and the whole reply; the page
  // gets only the first two events, then the stream ends without done.
  let broken = false;
  await page.route(
    (url) => url.pathname === "/api/messages",
    async (route) => {
      if (route.request().method() !== "POST" || broken) return route.continue();
      broken = true;
      const real = await route.fetch();
      const events = (await real.text()).split("\n\n").filter((block) => /^event: (message|text)$/m.test(block));
      const partial = [events.find((b) => b.startsWith("event: message")), events.find((b) => b.startsWith("event: text"))].join("\n\n");
      return route.fulfill({ status: 200, contentType: "text/event-stream", body: `${partial}\n\n` });
    },
  );
  await send(page, "What is in the plan?");
  const log = thread(page);
  await expect(log.getByRole("alert")).toHaveText("Parley couldn't finish that reply. Your message was saved, so you can ask again.");
  await expect(page.getByLabel("Message Parley")).toBeEnabled();

  await page.reload();
  await expect(log.getByRole("article", { name: /, you$/ }).last()).toContainText("What is in the plan?");
  await expect(log.getByText("Here's the plan.", { exact: true })).toBeVisible();
  await expect(log.getByRole("alert")).toHaveCount(0);
});

test("a file attached in a search thread goes with the message and Parley reads it", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  const search = await createSearch(request, account);
  await openAs(page, account, `/searches/${search.id}`);
  await expect(page.getByText("Nothing here yet.")).toBeVisible();
  await page.getByTestId("attach-input").setInputFiles(fileWith("staff-data-engineer.txt", JOB_DESCRIPTION));
  await expect(page.getByRole("list", { name: "Attached files" }).getByText("staff-data-engineer.txt")).toBeVisible();
  await page.getByLabel("Message Parley").fill("Here's the role.");
  const sent = page.waitForRequest((r) => r.url().endsWith("/api/messages") && r.method() === "POST");
  await page.getByRole("button", { name: "Send" }).click();
  const body = (await sent).postDataJSON() as { body: string; files: string[] };
  expect(body.body).toBe("Here's the role.");
  expect(body.files).toHaveLength(1);

  const mine = thread(page).getByRole("article", { name: /, you$/ });
  await expect(mine).toContainText("Here's the role.");
  await expect(mine.getByRole("region", { name: "File: staff-data-engineer.txt" })).toBeVisible();
  await expect(thread(page).getByRole("article", { name: "Parley, Planner" })).toContainText(`Here's a plan for ${JOB_TITLE}.`);
  await expect(planCard(page, JOB_TITLE)).toBeVisible();
  await expect(page.getByRole("list", { name: "Attached files" })).toHaveCount(0);
  await page.reload();
  await expect(thread(page).getByRole("region", { name: "File: staff-data-engineer.txt" })).toBeVisible();
});

test("Try again on a failed message resends the files it carried", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  const search = await createSearch(request, account);
  await openAs(page, account, `/searches/${search.id}`);
  await page.getByTestId("attach-input").setInputFiles(fileWith("notes.txt", "Staff Data Engineer, Lakeview"));
  await expect(page.getByRole("list", { name: "Attached files" }).getByText("notes.txt")).toBeVisible();
  await page.getByLabel("Message Parley").fill("simulate an error please");
  const first = page.waitForRequest((r) => r.url().endsWith("/api/messages") && r.method() === "POST");
  await page.getByRole("button", { name: "Send" }).click();
  const { files } = (await first).postDataJSON() as { files: string[] };
  expect(files).toHaveLength(1);

  const notice = thread(page).locator('[data-card="notice"]').first();
  await expect(notice).toBeVisible();
  const resend = page.waitForRequest((r) => r.url().endsWith("/api/messages") && r.method() === "POST");
  await notice.getByRole("button", { name: "Try again" }).click();
  const again = (await resend).postDataJSON() as { body: string; files: string[] };
  expect(again.body).toBe("simulate an error please");
  expect(again.files).toEqual(files);
  await expect(notice.getByText("Resolved")).toBeVisible();
  await expect(thread(page).locator('[data-card="notice"]')).toHaveCount(2);
});

test("a run that needs too much work ends in a warning without a retry", async ({ page, request }) => {
  await onDraftSearch(page, request);
  await send(page, "simulate a long run");
  const notice = thread(page).locator('[data-card="notice"]');
  await expect(notice).toHaveCount(1);
  await expect(notice).toContainText(
    "This request needed more work than one reply allows, so Parley stopped. Try asking for it in smaller steps.",
  );
  await expect(notice).toHaveAttribute("data-need", "true");
  await expect(notice).toHaveCSS("border-top-color", "rgb(239, 223, 174)");
  await expect(notice.getByRole("button", { name: "Try again" })).toHaveCount(0);
  await notice.getByRole("button", { name: "Dismiss" }).click();
  await expect(notice.getByText("Resolved")).toBeVisible();
  await expect(notice).not.toHaveAttribute("data-need", "true");
  await page.reload();
  const stored = thread(page).locator('[data-card="notice"]');
  await expect(stored.getByText("Resolved")).toBeVisible();
  await expect(stored.getByRole("button", { name: "Dismiss" })).toHaveCount(0);
});

test("the reply shows what Parley is doing while it reads a description", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  const search = await createSearch(request, account);
  await openAs(page, account, `/searches/${search.id}`);
  // FakeLLM waits before each turn of a slow reply, so the Planner's status stays up while it
  // waits to show the plan.
  await send(page, `${JOB_DESCRIPTION}\n\nsimulate a slow reply`);
  const reply = thread(page).locator('article[aria-busy="true"]');
  await expect(reply.getByRole("status")).toHaveText("Reading the job description", { timeout: 10_000 });
  await expect(planCard(page, JOB_TITLE)).toBeVisible({ timeout: 15_000 });
  await expect(reply).toHaveCount(0, { timeout: 15_000 });
});

test("About this search on a new search says what's missing", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  const search = await createSearch(request, account);
  await openAs(page, account, `/searches/${search.id}`);
  await page.getByRole("button", { name: /New search/ }).first().click();
  const panel = page.getByRole("complementary", { name: "About this search" });
  await expect(panel.getByRole("region", { name: "Objective" })).toContainText("No objective yet.");
  await expect(panel.getByRole("region", { name: "Scoring rubric" })).toContainText("No rubric yet.");
  await expect(panel.getByRole("region", { name: "Must have" })).toContainText("None yet.");
  await expect(panel.getByRole("region", { name: "Role" })).toContainText("Draft");
});

test("About this search says when the search can't be loaded, and Try again recovers", async ({ page, request }) => {
  const account = await newAccount(request, "drafting");
  const search = await firstSearch(request, account);
  // Every read of the search fails until the API is "back" (the dev build mounts twice, so
  // failing only the first request isn't enough).
  let down = true;
  await page.route(
    (url) => url.pathname === `/api/searches/${search.id}`,
    (route) => {
      if (route.request().method() !== "GET" || !down) return route.continue();
      return route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" });
    },
  );
  await openAs(page, account, `/searches/${search.id}`);
  await expect(planCard(page, TITLE)).toBeVisible();
  await page.getByRole("button", { name: new RegExp(TITLE) }).first().click();
  const panel = page.getByRole("complementary", { name: "About this search" });
  await expect(panel.getByRole("alert")).toHaveText("This search couldn't be loaded.");
  down = false;
  await panel.getByRole("button", { name: "Try again" }).click();
  await expect(panel.getByRole("region", { name: "Objective" })).toContainText("Hire one engineer to own the ledger and payouts services this quarter.");
  await expect(panel.getByRole("alert")).toHaveCount(0);
});

test("when Pause fails the top bar says so and the search stays live", async ({ page, request }) => {
  const account = await newAccount(request, "started");
  const search = await firstSearch(request, account);
  let failed = false;
  await page.route(
    (url) => url.pathname === `/api/searches/${search.id}`,
    (route) => {
      if (route.request().method() !== "PATCH" || failed) return route.continue();
      failed = true;
      return route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" });
    },
  );
  await openAs(page, account, `/searches/${search.id}`);
  const pause = page.getByRole("button", { name: "Pause" });
  await pause.click();
  await expect(page.getByRole("alert")).toHaveText("The search couldn't be changed. Try again.");
  await expect(pause).toBeEnabled();
  await expect(page.getByRole("button", { name: "Resume" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: new RegExp(`${search.title}.*Live`) })).toBeVisible();
  const list = await request.get(`${API_URL}/api/searches/${search.id}`, { headers: { Authorization: `Bearer ${account.token}` } });
  expect(((await list.json()) as { status: string }).status).toBe("live");

  await pause.click();
  await expect(page.getByRole("button", { name: "Resume" })).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
});

/* ---------- a closed search, and card actions that fail ---------- */

/** Fails the next POST /api/act with a 500 and lets every later one through. */
async function failNextAct(page: Page): Promise<void> {
  let failed = false;
  await page.route("**/api/act", (route) => {
    if (failed) return route.continue();
    failed = true;
    return route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" });
  });
}

test("a closed search reads as closed: no Pause or Resume, no edits, no Start and no suggestions", async ({ page, request }) => {
  const account = await signedInAt(page, request, "active");
  await page.getByRole("navigation", { name: "Searches" }).getByRole("link", { name: /^Data Engineer/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Data Engineer");
  await expect(page.getByRole("button", { name: /Data Engineer.*Closed/ })).toBeVisible();

  const card = planCard(page, "Data Engineer");
  await expect(card).toBeVisible();
  await expect(card.getByText("This search is closed.")).toBeVisible();
  await expect(card.getByText("Closed", { exact: true })).toBeVisible();
  await expect(card.getByRole("button", { name: /^Edit / })).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Start search" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Pause" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Resume" })).toHaveCount(0);
  // No suggestion chips above the composer: every button in its column is the composer's own.
  const composer = page.getByLabel("Message Parley").locator("xpath=ancestor::form[1]/..");
  await expect(composer.locator(":scope > div button")).toHaveCount(0);

  // The API keeps it closed too.
  const searches = await searchesOf(request, account);
  const id = searches.find((s) => s.status === "closed")!.id;
  const reopened = await request.patch(`${API_URL}/api/searches/${id}`, {
    headers: { Authorization: `Bearer ${account.token}` },
    data: { status: "live" },
  });
  expect(reopened.status()).toBe(409);
  expect(((await reopened.json()) as { detail: { code: string } }).detail.code).toBe("action_refused");
});

test("Close search in About this search asks first, then closes the search for good", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
  await page.getByRole("button", { name: new RegExp(TITLE) }).first().click();
  const panel = page.getByRole("complementary", { name: "About this search" });
  const section = panel.getByRole("region", { name: "Close this search" });
  await section.getByRole("button", { name: "Close search" }).click();
  const confirm = section.getByRole("group", { name: "Confirm closing the search" });
  await expect(confirm).toContainText("A closed search can't be opened again.");

  // Keep it open changes nothing.
  await confirm.getByRole("button", { name: "Keep it open" }).click();
  await expect(confirm).toHaveCount(0);
  expect((await apiGet<SearchSummary[]>(request, account, "/api/searches")).find((s) => s.id === search.id)?.status).toBe("live");

  await section.getByRole("button", { name: "Close search" }).click();
  const patch = page.waitForResponse((r) => r.url().endsWith(`/api/searches/${search.id}`) && r.request().method() === "PATCH");
  await section.getByRole("group").getByRole("button", { name: "Close search" }).click();
  const response = await patch;
  expect(response.status()).toBe(200);
  expect(response.request().postDataJSON()).toEqual({ status: "closed" });

  // The screen reads as closed: the chip and the panel say so, the section is gone, there's no
  // Pause, Resume, Start or suggestion, and the people card can't be decided on.
  await expect(page.getByRole("button", { name: new RegExp(`${TITLE}.*Closed`) })).toBeVisible();
  await expect(panel.getByRole("region", { name: "Role" })).toContainText("Closed");
  await expect(panel.getByRole("region", { name: "Close this search" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Pause" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Resume" })).toHaveCount(0);
  await expect(planCard(page, TITLE).first().getByRole("button", { name: "Start search" })).toHaveCount(0);
  await expect(peopleCard(page).first().getByText("This search is closed, so its people can't change.")).toBeVisible();
  const composer = page.getByLabel("Message Parley").locator("xpath=ancestor::form[1]/..");
  await expect(composer.locator(":scope > div button")).toHaveCount(0);
  expect((await apiGet<SearchSummary[]>(request, account, "/api/searches")).find((s) => s.id === search.id)?.status).toBe("closed");

  // It stays closed after a reload.
  await page.reload();
  await expect(page.getByRole("button", { name: new RegExp(`${TITLE}.*Closed`) })).toBeVisible();
});

test("a draft search can be closed too", async ({ page, request }) => {
  const { account, search } = await onDraftSearch(page, request);
  await page.getByRole("button", { name: new RegExp(TITLE) }).first().click();
  const section = page.getByRole("complementary", { name: "About this search" }).getByRole("region", { name: "Close this search" });
  await section.getByRole("button", { name: "Close search" }).click();
  await section.getByRole("group").getByRole("button", { name: "Close search" }).click();
  await expect(page.getByRole("button", { name: new RegExp(`${TITLE}.*Closed`) })).toBeVisible();
  expect((await apiGet<SearchSummary[]>(request, account, "/api/searches")).find((s) => s.id === search.id)?.status).toBe("closed");
});

test("a close that doesn't reach the API says so and leaves the search open", async ({ page, request }) => {
  const { account, search } = await onActiveSearch(page, request);
  await page.getByRole("button", { name: new RegExp(TITLE) }).first().click();
  const section = page.getByRole("complementary", { name: "About this search" }).getByRole("region", { name: "Close this search" });
  await section.getByRole("button", { name: "Close search" }).click();
  // The real API never refuses to close an open search, so the request fails on the way instead.
  const patches = (url: URL) => url.pathname === `/api/searches/${search.id}`;
  await page.route(patches, (route) => (route.request().method() === "PATCH" ? route.abort("connectionrefused") : route.continue()));
  await section.getByRole("group").getByRole("button", { name: "Close search" }).click();
  await expect(section.getByRole("alert")).toHaveText("Parley's server can't be reached. Check your connection and try again.");
  // The question stays, so the recruiter can try again.
  await expect(section.getByRole("group", { name: "Confirm closing the search" })).toBeVisible();
  await page.unroute(patches);
  expect((await apiGet<SearchSummary[]>(request, account, "/api/searches")).find((s) => s.id === search.id)?.status).toBe("live");
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();

  await section.getByRole("group").getByRole("button", { name: "Close search" }).click();
  await expect(page.getByRole("button", { name: new RegExp(`${TITLE}.*Closed`) })).toBeVisible();
});

test("with reduced motion a new message appears without fading up", async ({ page, request }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await onDraftSearch(page, request);
  await send(page, "Set the bar to 85");
  const mine = thread(page).getByRole("article", { name: /, you$/ }).filter({ hasText: "Set the bar to 85" });
  await expect(mine).toBeVisible();
  const reply = thread(page).getByRole("article", { name: "Parley, Planner" }).filter({ hasText: "Done. I updated the line section." });
  await expect(reply).toBeVisible();
  // Once the stream ends, the streamed articles are replaced by the stored messages; read those.
  await expect(page.getByLabel("Message Parley")).toHaveValue("");
  await expect(thread(page).locator('article[aria-busy="true"]')).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Attach a file" })).toBeEnabled();
  for (const article of [mine, reply]) {
    // Polled, so a read that lands on an article being swapped out is simply read again.
    await expect
      .poll(() => article.evaluate((el) => ({ name: getComputedStyle(el).animationName, opacity: getComputedStyle(el).opacity })))
      .toEqual({ name: "none", opacity: "1" });
  }
});

test("without reduced motion a new message fades up over 200ms", async ({ page, request }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await onDraftSearch(page, request);
  await send(page, "Set the bar to 85");
  const mine = thread(page).getByRole("article", { name: /, you$/ }).filter({ hasText: "Set the bar to 85" });
  await expect(mine).toBeVisible();
  await expect
    .poll(() => mine.evaluate((el) => ({ name: getComputedStyle(el).animationName, duration: getComputedStyle(el).animationDuration })))
    .toEqual({ name: "rise", duration: "0.2s" });
});

test("when Dismiss fails the notice says so and stays, and a second Dismiss resolves it", async ({ page, request }) => {
  await onDraftSearch(page, request);
  await send(page, "simulate the daily limit");
  const notice = thread(page).locator('[data-card="notice"]');
  await expect(notice).toHaveCount(1);
  await failNextAct(page);
  const dismiss = notice.getByRole("button", { name: "Dismiss" });
  await dismiss.click();
  await expect(notice.getByRole("alert")).toHaveText("That didn't work. Try again.");
  await expect(notice).toHaveAttribute("data-need", "true");
  await expect(dismiss).toBeEnabled();

  await dismiss.click();
  await expect(notice.getByText("Resolved")).toBeVisible();
  await expect(notice.getByRole("alert")).toHaveCount(0);
});

test("when a stored file can't be opened the card says so, and Open works on the next click", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  const search = await createSearch(request, account);
  const auth = { Authorization: `Bearer ${account.token}` };
  const longer = `${JOB_DESCRIPTION}\n\nWhat you'll do\nRun the nightly pricing jobs.\nOwn the warehouse models.\nMentor two engineers.`;
  const uploaded = await request.post(`${API_URL}/api/files`, {
    headers: auth,
    multipart: { file: { name: "role.txt", mimeType: "text/plain", buffer: Buffer.from(longer) } },
  });
  expect(uploaded.status(), await uploaded.text()).toBe(201);
  const { key } = (await uploaded.json()) as { key: string };
  const posted = await request.post(`${API_URL}/api/messages`, { headers: auth, data: { search_id: search.id, body: "The role.", files: [key] } });
  expect(posted.ok(), await posted.text()).toBe(true);

  await openAs(page, account, `/searches/${search.id}`);
  const file = thread(page).getByRole("region", { name: "File: role.txt" });
  await expect(file).toBeVisible();
  await failNextAct(page);
  const open = file.getByRole("button", { name: "Open" });
  await open.click();
  await expect(file.getByRole("alert")).toHaveText("The file couldn't be opened. Try again.");
  await expect(file).not.toContainText("Mentor two engineers.");

  await open.click();
  await expect(file).toContainText("Mentor two engineers.");
  await expect(file.getByRole("alert")).toHaveCount(0);
  await expect(file.getByRole("button", { name: "Show less" })).toBeVisible();
});

test("a card whose item is gone says it's no longer available", async ({ page, request }) => {
  const account = await newAccount(request, "drafting");
  const search = await firstSearch(request, account);
  // The first card read comes back without the plan's ref, as it would once the row is gone.
  let answered = false;
  await page.route(
    (url) => url.pathname === "/api/cards",
    (route) => {
      if (answered) return route.continue();
      answered = true;
      // e2e-mocks: allow. An empty answer is what the API gives once the row is gone, and the
      // API has no route that deletes a search to produce it for real.
      return route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
    },
  );
  await openAs(page, account, `/searches/${search.id}`);
  const gone = page.getByRole("region", { name: "Card unavailable" });
  await expect(gone).toHaveText("This card is no longer available.");
  await expect(planCard(page, TITLE)).toHaveCount(0);
});
