import { expect, test, type Page } from "@playwright/test";

import { API_URL, MARKETING_HEADING, newAccount, openAs, searchesOf, signedInAt, todayHeading } from "./helpers";

/* The signed-in shell on the real stack: Today, the sidebar and its counts, keyboard shortcuts,
   the screens that arrive in later milestones, not found, the search list failing or still
   loading, the phone drawer, and both themes. */

/** Moves focus off any field, so a key press reaches the page's own shortcuts. */
async function blurFocus(page: Page): Promise<void> {
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
}

test("Today greets a new recruiter with nothing waiting", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await expect(page.getByText("Nothing needs you right now")).toBeVisible();
  await expect(page.getByText("People to approve, drafts and replies will appear here once a search is running.")).toBeVisible();
  await expect(page.getByText("You approve every message before it sends")).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Searches" })).toHaveText("No searches yet. Start one with New search.");
});

test("Today and the sidebar show an active recruiter's searches and what needs them", async ({ page, request }) => {
  const account = await signedInAt(page, request, "active");
  await expect(todayHeading(page, account.name)).toBeVisible();

  // The account's searches as the API sees them: the counts on screen must be these, summed.
  const all = await searchesOf(request, account);
  const total = all.reduce((sum, s) => sum + s.needs, 0);
  const waitingSearches = all.filter((s) => s.needs > 0);
  const quiet = all.filter((s) => s.needs === 0);
  expect(total, "the active demo stage has things waiting").toBeGreaterThan(1);
  expect(quiet.length, "the active demo stage has a search with nothing waiting").toBeGreaterThan(0);

  const sidebar = page.getByRole("complementary", { name: "Sidebar" });
  const searches = sidebar.getByRole("navigation", { name: "Searches" });
  await expect(searches.getByRole("link")).toHaveCount(all.length);
  for (const s of all) {
    await expect(searches.getByRole("link", { name: s.title })).toBeVisible();
  }

  // The top bar chip, the Needs you header and the sidebar badge all carry the summed count.
  await expect(page.locator("main header").getByText(`${total} need you`, { exact: true })).toBeVisible();
  await expect(sidebar.getByRole("link", { name: /Needs you/ })).toHaveText(new RegExp(`Needs you\\s*${total}$`));

  const waiting = page.getByRole("region", { name: "Needs you" });
  await expect(waiting.getByText(`${total} items`, { exact: true })).toBeVisible();
  await expect(waiting.getByRole("link", { name: "Open" })).toHaveCount(waitingSearches.length);
  for (const s of waitingSearches) {
    await expect(waiting.getByText(s.title, { exact: true })).toBeVisible();
    await expect(waiting.getByText(`${s.needs} item${s.needs === 1 ? "" : "s"} waiting for you`, { exact: true })).toBeVisible();
  }
  // A search with nothing waiting is left out of Today's list.
  for (const s of quiet) {
    await expect(waiting.getByText(s.title, { exact: true })).toHaveCount(0);
  }

  const [first] = waitingSearches;
  if (!first) throw new Error("no waiting search");
  await waiting.getByRole("link", { name: "Open" }).first().click();
  await expect(page).toHaveURL(new RegExp(`/searches/${encodeURIComponent(first.id)}$`));
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(first.title);
});

test("sending from Today offers to start a search with the message", async ({ page, request }) => {
  await signedInAt(page, request, "new");
  const box = page.getByLabel("Message Parley");
  await box.fill("Find me a payments engineer in Toronto");
  await box.press("Enter");
  await expect(page.getByRole("status")).toHaveText(
    "Parley answers inside a search for now. Start a search with this message and Parley will reply with a plan.",
  );
  // Enter sent the message rather than adding a line.
  await expect(box).toHaveValue("Find me a payments engineer in Toronto");

  await page.getByRole("button", { name: "Start a search with this" }).click();
  await expect(page).toHaveURL(/\/searches\/[^/]+$/);
  const log = page.getByRole("log", { name: "Conversation" });
  await expect(log.getByText("Find me a payments engineer in Toronto")).toBeVisible();
  // FakeLLM's Planner answers a short message by asking for the description.
  await expect(log.getByRole("article", { name: "Parley, Planner" })).toContainText("Paste the job description");
  await expect(page.getByRole("navigation", { name: "Searches" }).getByRole("link", { name: "New search" })).toBeVisible();
});

test("the Today composer: Send, Shift+Enter, the empty box and Attach", async ({ page, request }) => {
  await signedInAt(page, request, "new");
  const box = page.getByLabel("Message Parley");
  const send = page.getByRole("button", { name: "Send" });
  const status = page.getByRole("status");

  // Nothing to send while the box is empty or holds only spaces, and Enter does nothing either.
  await expect(send).toBeDisabled();
  await box.fill("   ");
  await expect(send).toBeDisabled();
  await box.press("Enter");
  await expect(status).toHaveCount(0);

  // Files are attached from New search, and the button says so.
  const attach = page.getByRole("button", { name: "Attach a file" });
  await expect(attach).toBeDisabled();
  await expect(attach).toHaveAttribute("title", "Attach a job description from New search");

  // Shift+Enter adds a line and sends nothing.
  await box.fill("");
  await box.pressSequentially("Payments engineer");
  await box.press("Shift+Enter");
  await box.pressSequentially("Toronto or remote");
  await expect(box).toHaveValue("Payments engineer\nToronto or remote");
  await expect(status).toHaveCount(0);

  // The Send button sends.
  await expect(send).toBeEnabled();
  await send.click();
  await expect(status).toContainText("Parley answers inside a search for now.");

  // Typing again clears the note.
  await box.pressSequentially(".");
  await expect(status).toHaveCount(0);
});

test("N opens New search from anywhere except a text field", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await page.getByLabel("Message Parley").press("n");
  await expect(page).toHaveURL(/\/$/);
  await page.getByLabel("Message Parley").blur();
  await page.keyboard.press("n");
  await expect(page).toHaveURL(/\/new$/);
  await expect(page.getByRole("heading", { name: "New search", level: 1 })).toBeVisible();
});

test("N with a modifier leaves the page alone", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await blurFocus(page);
  for (const chord of ["Meta+n", "Control+n", "Alt+n", "Shift+N"]) {
    await page.keyboard.press(chord);
    await expect(page, `${chord} stays on Today`).toHaveURL(/\/$/);
  }
  await expect(todayHeading(page, account.name)).toBeVisible();
  // A bare N still works afterwards, so the presses above reached the page.
  await page.keyboard.press("n");
  await expect(page).toHaveURL(/\/new$/);
});

test("N does nothing in Settings' fields", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/settings");
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  const limit = page.getByLabel("Send at most");
  await limit.focus();
  await page.keyboard.press("n");
  await expect(page).toHaveURL(/\/settings$/);
  await page.getByLabel("Time zone").focus();
  await page.keyboard.press("n");
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
});

test("N does nothing on the public pages", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();
  await blurFocus(page);
  await page.keyboard.press("n");
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();

  await page.goto("/signin");
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
  await blurFocus(page);
  await page.keyboard.press("n");
  await expect(page).toHaveURL(/\/signin$/);
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
});

test("the sidebar links open each screen", async ({ page, request }) => {
  await signedInAt(page, request, "drafting");
  const sidebar = page.getByRole("complementary", { name: "Sidebar" });

  await sidebar.getByRole("link", { name: /Needs you/ }).click();
  await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();

  await sidebar.getByRole("link", { name: /Ground rules/ }).click();
  await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
  await page.getByRole("link", { name: "Open Settings" }).click();
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();

  await sidebar.getByRole("link", { name: /New search/ }).click();
  await expect(page.getByRole("heading", { name: "New search", level: 1 })).toBeVisible();

  await sidebar.getByRole("navigation", { name: "Searches" }).getByRole("link").first().click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Senior Backend Engineer, Payments");
  await expect(page.getByRole("log", { name: "Conversation" })).toBeVisible();

  await sidebar.getByRole("link", { name: "Today", exact: true }).first().click();
  await expect(page).toHaveURL(/\/$/);
});

test("a search that isn't the recruiter's, and an unknown address, say so", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/searches/0193e0c4-0000-7000-8000-000000000000");
  await expect(page.getByRole("heading", { name: "Search not found" })).toBeVisible();
  await page.getByRole("link", { name: "Go to Today" }).click();
  await expect(page).toHaveURL(/\/$/);

  await page.goto("/no/such/page");
  await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
});

test("when the search list fails, the sidebar and Today say so, and a search still opens", async ({ page, request }) => {
  const account = await newAccount(request, "active");
  // Only the list fails; /api/me and everything else reach the real API. A server error on
  // this one route is a failure the real stack can't produce on demand.
  await page.route(
    (url) => url.pathname === "/api/searches",
    (route) => route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" }),
  );
  await openAs(page, account);
  await expect(todayHeading(page, account.name)).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Searches" })).toHaveText(
    "Searches couldn't be loaded. Reload the page to try again.",
  );
  await expect(page.getByText("Your searches couldn't be loaded, so this list may be incomplete.")).toBeVisible();

  // A search's own page reads the search itself, so it opens without the list.
  const [first] = await searchesOf(request, account);
  if (!first) throw new Error("the active demo stage has searches");
  await page.goto(`/searches/${first.id}`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(first.title);
  await expect(page.getByRole("log", { name: "Conversation" })).toBeVisible();
});

test("a search page shows the conversation loading until it arrives", async ({ page, request }) => {
  const account = await newAccount(request, "drafting");
  const list = await request.get(`${API_URL}/api/searches`, { headers: { Authorization: `Bearer ${account.token}` } });
  const [search] = (await list.json()) as { id: string; title: string }[];
  expect(search).toBeDefined();

  // Hold the real thread request until the loading state has been seen, then let it through.
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(
    (url) => url.pathname === "/api/messages",
    async (route) => {
      await held;
      await route.continue();
    },
  );
  await openAs(page, account, `/searches/${search!.id}`);
  await expect(page.getByText("Loading the conversation.")).toBeVisible();
  release();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(search!.title);
  await expect(page.getByRole("log", { name: "Conversation" })).toBeVisible();
  await expect(page.getByText("Loading the conversation.")).toHaveCount(0);
});

test("the card gallery route is reachable", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/dev/cards");
  await expect(page.getByRole("heading", { name: "Cards", level: 1 })).toBeVisible();
});

test("the sidebar collapses and stays collapsed after a reload", async ({ page, request }) => {
  await signedInAt(page, request, "new");
  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  await expect(page.getByRole("button", { name: "Expand sidebar" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "Expand sidebar" })).toBeVisible();
  await page.getByRole("button", { name: "Expand sidebar" }).click();
  await expect(page.getByRole("button", { name: "Collapse sidebar" })).toBeVisible();
});

test("on a phone the sidebar opens as a drawer and closes with Escape", async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const account = await signedInAt(page, request, "new");
  await expect(todayHeading(page, account.name)).toBeVisible();
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toBeHidden();
  await page.getByRole("button", { name: "Open menu" }).click();
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toBeHidden();
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.getByRole("complementary", { name: "Sidebar" }).getByRole("link", { name: /Settings/ }).click();
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toBeHidden();
});

for (const scheme of ["light", "dark"] as const) {
  test(`the shell follows a ${scheme} system theme`, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: scheme });
    const account = await signedInAt(page, request, "active");
    await expect(todayHeading(page, account.name)).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
    const background = await page.locator("main").evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(background).toBe(scheme === "dark" ? "rgb(19, 20, 22)" : "rgb(255, 255, 255)");
  });
}
