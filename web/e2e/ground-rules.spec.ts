import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { expect, test } from "@playwright/test";

import {
  API_URL,
  apiCall,
  apiGet,
  candidateId,
  changeRules,
  eventually,
  messagesOf,
  newAccount,
  openAs,
  quietAroundNow,
  send,
  signedInAt,
  thread,
  type SearchSummary,
} from "./helpers";

type Usage = { sends_today: number; daily_limit: number; quiet_until: string | null; tz: string };
type RawLog = { entries: { verb: string; who: string; text: string | null }[]; before: string | null };

/** The verbs Recent decisions lists (api/app/activity.py, DECISION_VERBS). */
const DECISION_VERBS = new Set([
  "stage.changed",
  "draft.approved",
  "draft.discarded",
  "message.sent",
  "send.failed",
  "send.deferred",
  "search.started",
  "search.status_changed",
  "brief.section_set",
  "rules.changed",
  "block.added",
  "block.removed",
  "connection.saved",
  "connection.removed",
  "reply.taken_over",
  "handoff.resolved",
  "candidate.opted_out",
  "candidate.unsubscribed",
  "email.bounced",
]);

/** A Recruiter export with `count` invented people, in the columns of fixtures/recruiter-export.csv. */
function bigExport(count: number): string {
  const dir = mkdtempSync(join(tmpdir(), "parley-e2e-"));
  const path = join(dir, "big-recruiter-export.csv");
  const rows = ["First Name,Last Name,Headline,Location,Current Title,Current Company,Email Address,Profile URL"];
  for (let i = 0; i < count; i++) {
    rows.push(`Person${i},Bulk${i},Backend Engineer,"Toronto, Ontario, Canada",Backend Engineer,Company ${i},,https://www.linkedin.com/in/bulk-person-${i}-e2e`);
  }
  writeFileSync(path, rows.join("\n"));
  return path;
}

/* Ground rules on the real stack (plan 13 M6): what the recruiter approves, the daily limit and
   quiet hours, hand-off rules, never contact and the Gmail it sends from, and the recent
   decisions from the log. The rules save through PUT /api/settings and come back after a reload;
   invalid values are refused with a reason under each field, in the browser and by the API. The
   never-contact list has its own spec (never-contact.spec.ts). */

test("rules save and are still there after a reload", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/rules");
  await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
  const save = page.getByRole("button", { name: "Save changes" }).first();
  await expect(save).toBeDisabled();

  await page.getByRole("radio", { name: /Intros only/ }).click();
  await page.getByLabel("Send at most").fill("25");
  await page.getByLabel("Don't send between").fill("20:00");
  await page.getByLabel("and", { exact: true }).fill("07:30");
  await page.getByLabel("Time zone").selectOption("America/Vancouver");
  await page.getByLabel("New hand-off rule").fill("asks about visa sponsorship");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await page.getByRole("button", { name: "Remove" }).first().click();
  await expect(page.getByText("You have unsaved changes.")).toBeVisible();
  await save.click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." })).toBeVisible();
  await expect(save).toBeDisabled();

  await page.reload();
  await expect(page.getByRole("radio", { name: /Intros only/ })).toHaveAttribute("aria-checked", "true");
  await expect(page.getByLabel("Send at most")).toHaveValue("25");
  await expect(page.getByLabel("Don't send between")).toHaveValue("20:00");
  await expect(page.getByLabel("and", { exact: true })).toHaveValue("07:30");
  await expect(page.getByLabel("Time zone")).toHaveValue("America/Vancouver");
  const rules = page.getByLabel(/^Hand-off rule \d+$/);
  await expect(rules.last()).toHaveValue("asks about visa sponsorship");

  // Today reads the saved approval mode.
  await page.getByRole("link", { name: "Today", exact: true }).first().click();
  await expect(page.getByText("You approve each intro, and follow-ups send on schedule")).toBeVisible();
});

test("invalid rules are refused in the browser with the reason under each field", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/rules");
  const puts: string[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).pathname === "/api/settings" && r.method() === "PUT") puts.push(r.url());
  });
  await page.getByLabel("Send at most").fill("0");
  await page.getByLabel("Don't send between").fill("25:00");
  await page.getByRole("button", { name: "Save changes" }).first().click();

  await expect(page.getByRole("alert").filter({ hasText: "Some rules need a fix" })).toHaveText(
    "Some rules need a fix before they can be saved.",
  );
  await expect(page.getByText("Use a whole number from 1 to 200.")).toBeVisible();
  await expect(page.getByLabel("Send at most")).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByText("Use a time like 19:00.")).toBeVisible();
  await expect(page.getByLabel("Don't send between")).toHaveAttribute("aria-invalid", "true");
  expect(puts).toHaveLength(0);

  await page.reload();
  await expect(page.getByLabel("Send at most")).toHaveValue("40");
  await expect(page.getByLabel("Don't send between")).toHaveValue("19:00");
});

test("quiet hours that start and end at the same time mean none, and save", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new", "/rules");
  await page.getByLabel("Don't send between").fill("08:00");
  await page.getByLabel("and", { exact: true }).fill("08:00");
  await expect(page.getByText("The same start and end mean no quiet hours, so emails send at any time of day.")).toBeVisible();
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." })).toBeVisible();
  const saved = await (await request.get(`${API_URL}/api/settings`, { headers: { Authorization: `Bearer ${account.token}` } })).json();
  expect(saved.quiet_hours).toMatchObject({ from: "08:00", to: "08:00" });
});

test("a duplicate hand-off rule is saved once, and an emptied one is dropped", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/rules");
  const rules = page.getByLabel(/^Hand-off rule \d+$/);
  await expect(rules.first()).toBeVisible();
  const before = await rules.count();
  expect(before).toBeGreaterThan(1);
  const first = await rules.first().inputValue();
  const second = await rules.nth(1).inputValue();
  await page.getByLabel("New hand-off rule").fill(`  ${first.toUpperCase()} `);
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(rules).toHaveCount(before + 1);
  await rules.nth(1).fill("  ");
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." })).toBeVisible();
  await expect(rules).toHaveCount(before - 1);
  await page.reload();
  await expect(rules).toHaveCount(before - 1);
  await expect(rules.first()).toHaveValue(first);
  for (const value of await rules.evaluateAll((els) => els.map((el) => (el as HTMLInputElement).value))) {
    expect(value).not.toBe(second);
  }
});

test("the API refuses a rule that gets past the browser, and the page shows its reason", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new", "/rules");

  // The API checks on its own: an unknown time zone is refused with a reason.
  const direct = await request.get(`${API_URL}/api/settings`, { headers: { Authorization: `Bearer ${account.token}` } });
  const rules = (await direct.json()) as { quiet_hours: { tz: string } };
  const refused = await request.put(`${API_URL}/api/settings`, {
    headers: { Authorization: `Bearer ${account.token}` },
    data: { ...rules, quiet_hours: { ...rules.quiet_hours, tz: "Mars/Olympus_Mons" } },
  });
  expect(refused.status()).toBe(422);

  // The same value, slipped into the browser's request after its own checks, reaches the real
  // API, and its reason is what the page shows.
  await page.route("**/api/settings", async (route) => {
    if (route.request().method() !== "PUT") return route.continue();
    const body = route.request().postDataJSON() as { quiet_hours: { tz: string } };
    body.quiet_hours.tz = "Mars/Olympus_Mons";
    await route.continue({ postData: JSON.stringify(body) });
  });
  await page.getByLabel("Send at most").fill("25");
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await expect(page.getByRole("alert").filter({ hasText: "time zone" })).toHaveText(
    "Use a time zone name such as America/Toronto.",
  );
  await page.unroute("**/api/settings");
  await page.reload();
  await expect(page.getByLabel("Send at most")).toHaveValue("40");
});

test("a save the server fails says so, and the changes stay to try again", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/rules");
  // A server error is the one answer the real API won't give on demand.
  let fail = true;
  await page.route("**/api/settings", async (route) => {
    if (route.request().method() === "PUT" && fail) {
      return route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" });
    }
    return route.continue();
  });
  await page.getByLabel("Send at most").fill("25");
  const save = page.getByRole("button", { name: "Save changes" }).first();
  await save.click();
  await expect(page.getByRole("alert").filter({ hasText: "couldn't be saved" })).toHaveText(
    "Your rules couldn't be saved. Try again.",
  );
  await expect(page.getByLabel("Send at most")).toHaveValue("25");
  await expect(save).toBeEnabled();

  fail = false;
  await save.click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Send at most")).toHaveValue("25");
});

test("the sidebar opens Ground rules, with every section and the built-in hand-off", async ({ page, request }) => {
  await signedInAt(page, request, "new");
  await page.getByRole("complementary", { name: "Sidebar" }).getByRole("link", { name: /Ground rules/ }).click();
  await expect(page).toHaveURL(/\/rules$/);
  await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
  for (const name of ["What you approve", "Limits", "Hand the conversation to me when the candidate", "Never contact", "Sending from", "Recent decisions"]) {
    await expect(page.getByRole("heading", { name, level: 2 })).toBeVisible();
  }
  await expect(page.getByText("Always: anything only you can answer or promise.")).toBeVisible();
  await expect(page.getByText("Built in")).toBeVisible();
  await expect(page.getByRole("region", { name: "Gmail" }).getByTestId("gmail-status")).toHaveText("Not connected");
});

test("Gmail connects from Ground rules and comes back here", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new", "/rules");
  const gmail = page.getByRole("region", { name: "Gmail" });
  await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
  const start = page.waitForResponse((r) => r.url().includes("/api/connections/gmail/start"));
  await gmail.getByRole("button", { name: "Connect Gmail" }).click();
  expect(new URL((await start).url()).searchParams.get("return_to")).toBe("/rules");
  await expect(page).toHaveURL(/\/rules$/, { timeout: 15_000 });
  const back = page.getByRole("region", { name: "Gmail" });
  await expect(back.getByRole("status")).toHaveText("Gmail is connected. Approved emails send from it, and Parley reads replies to them.");
  await expect(back.getByTestId("gmail-status")).toHaveText(/^Connected/);
  // The outcome shows once, in the Gmail section, not again at the top of the page.
  await expect(page.getByRole("main").getByRole("status").filter({ hasText: "Gmail is connected" })).toHaveCount(1);
  const connections = await apiGet<{ provider: string; status: string }[]>(request, account, "/api/connections");
  expect(connections.find((c) => c.provider === "gmail")?.status).toBe("ok");
});

test("recent decisions list what the recruiter and Parley decided, newest first, with the reason", async ({ page, request }) => {
  // The active demo account closed a search because the role was filled and paused another.
  const account = await signedInAt(page, request, "active", "/rules");
  const decisions = page.getByRole("region", { name: "Recent decisions" });
  const list = decisions.getByRole("list", { name: "Decisions" });
  await expect(list.getByRole("listitem").first()).toBeVisible();
  // The close is days old, so it may sit behind Show older.
  const closed = list.getByRole("listitem").filter({ hasText: "Closed" }).filter({ hasText: "Role filled" });
  const older = decisions.getByRole("button", { name: "Show older" });
  for (let i = 0; i < 20 && (await closed.count()) === 0 && (await older.count()) > 0; i++) {
    await older.click();
    await expect(older).not.toHaveAttribute("aria-busy", "true");
  }
  await expect(closed).toHaveCount(1);
  await expect(closed).toContainText("You: Closed");

  // A change made on this page is the newest decision once the page reads the log again.
  await page.getByLabel("Send at most").fill("31");
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." })).toBeVisible();
  const log = await apiGet<{ entries: { verb: string }[] }>(request, account, "/api/log");
  expect(log.entries[0]?.verb).toBe("rules.changed");
  await page.reload();
  await expect(list.getByRole("listitem").first()).toContainText("You: Changed the daily limit");
});

test("Show older reveals more decisions", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  // Ten addresses added by hand are ten decisions, more than the page shows at first.
  for (let i = 0; i < 10; i++) {
    const added = await apiCall(request, account, "POST", "/api/blocks", { value: `older.${i}@rival.example` });
    expect(added.status(), await added.text()).toBe(201);
  }
  await openAs(page, account, "/rules");
  const decisions = page.getByRole("region", { name: "Recent decisions" });
  const items = decisions.getByRole("list", { name: "Decisions" }).getByRole("listitem");
  await expect(items).toHaveCount(8);
  await expect(items.first()).toHaveText(/You: Added older\.9@rival\.example to never contact/);
  await decisions.getByRole("button", { name: "Show older" }).click();
  await expect(items).toHaveCount(10);
  await expect(items.last()).toHaveText(/older\.0@rival\.example/);
  await expect(decisions.getByRole("button", { name: "Show older" })).toHaveCount(0);
});

test("decisions still show when an import has written more than a page of other activity since", async ({ page, request }) => {
  test.setTimeout(120_000);
  const account = await newAccount(request, "started");
  const added = await apiCall(request, account, "POST", "/api/blocks", { value: "before.import@rival.example" });
  expect(added.status(), await added.text()).toBe(201);
  const [search] = await apiGet<SearchSummary[]>(request, account, "/api/searches");
  await openAs(page, account, `/searches/${search!.id}`);
  await page.getByTestId("attach-input").setInputFiles(bigExport(120));
  await expect(page.getByRole("list", { name: "Attached files" })).toContainText("big-recruiter-export.csv");
  await send(page, "Add these people from my Recruiter project.");

  // One candidate.added row per person, all newer than the block: the newest hundred rows of the
  // activity hold no decision at all.
  const raw = await eventually(
    () => apiGet<RawLog>(request, account, "/api/log?limit=100"),
    (log) => log.entries.length === 100 && log.entries.every((e) => !DECISION_VERBS.has(e.verb)),
    60_000,
  );
  expect(raw.before).not.toBeNull();

  await page.goto("/rules");
  const decisions = page.getByRole("region", { name: "Recent decisions" });
  const items = decisions.getByRole("list", { name: "Decisions" }).getByRole("listitem");
  await expect(items.first()).toHaveText(/You: Added before\.import@rival\.example to never contact/);
  await expect(decisions.getByText(/^No decisions yet\./)).toHaveCount(0);
  // Every line is a decision in the API's words.
  const api = await apiGet<RawLog>(request, account, "/api/log?decisions=true&limit=8");
  await expect(items).toHaveCount(api.entries.length);
  for (const [i, entry] of api.entries.entries()) {
    await expect(items.nth(i)).toContainText(`${entry.who}: ${entry.text}`);
  }
});

test("Ground rules shows today's sends against the limit, and counts an email the fake Gmail sends", async ({ page, request }) => {
  const account = await newAccount(request, "outreach");
  const before = await apiGet<Usage>(request, account, "/api/settings/usage");
  await openAs(page, account, "/rules");
  const sends = page.getByTestId("sends-today");
  await expect(sends).toHaveText(`${before.sends_today} of ${before.daily_limit} sent today`);
  // The outreach account has no quiet hours.
  await expect(page.getByTestId("quiet-now")).toHaveText("It isn't quiet hours now.");

  // Approve Daniel's intro; the worker sends it through the fake Gmail on its next tick.
  const [search] = (await apiGet<SearchSummary[]>(request, account, "/api/searches")).filter((s) => s.status === "live");
  const daniel = await candidateId(request, account, search!.id, "Daniel Reyes");
  const intro = (await messagesOf(request, account, daniel)).find((m) => m.status === "draft")!;
  await page.goto(`/searches/${search!.id}`);
  const card = thread(page).getByRole("region", { name: "Intro email to Daniel Reyes" }).and(page.locator('[data-card="draft"]'));
  await card.getByRole("button", { name: "Approve and send" }).click();
  await eventually(
    () => messagesOf(request, account, daniel),
    (rows) => rows.find((m) => m.id === intro.id)?.status === "sent",
  );

  await page.goto("/rules");
  await expect(sends).toHaveText(`${before.sends_today + 1} of ${before.daily_limit} sent today`);
  // Saving a new limit reads the usage again.
  await page.getByLabel("Send at most").fill("12");
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await expect(sends).toHaveText(`${before.sends_today + 1} of 12 sent today`);
});

test("Ground rules says when quiet hours are on now and when they end", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  const quiet = quietAroundNow();
  await changeRules(request, account, (rules) => ({ ...rules, quiet_hours: quiet }));
  await openAs(page, account, "/rules");
  const [h, m] = quiet.to.split(":").map(Number);
  const end = new Date(2026, 0, 1, h!, m!).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  await expect(page.getByTestId("quiet-now")).toHaveText(`It's quiet hours now, so approved emails wait until ${end}.`);
  await expect(page.getByTestId("sends-today")).toHaveText("0 of 40 sent today");
});

test("today's sends show they're loading, and a failed read offers Try again", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  // Holding the request is the only way to see the loading state, and a server error is the one
  // answer the real API won't give on demand.
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  let fail = true;
  await page.route("**/api/settings/usage", async (route) => {
    await held;
    if (fail) return route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" });
    return route.continue();
  });
  await openAs(page, account, "/rules");
  await expect(page.getByLabel("Loading today's sends")).toBeVisible();
  release();
  const alert = page.getByRole("alert").filter({ hasText: "Today's sends couldn't be loaded." });
  await expect(alert).toBeVisible();
  fail = false;
  // Recent decisions loaded, so this is the only Try again on the page.
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(alert).toHaveCount(0);
  await expect(page.getByTestId("sends-today")).toHaveText("0 of 40 sent today");
});

test("a recruiter with no decisions yet is told so", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/rules");
  await expect(page.getByRole("region", { name: "Recent decisions" }).getByText(/^No decisions yet\./)).toBeVisible();
});

test("recent decisions show they're loading, and a failed load offers Try again", async ({ page, request }) => {
  const account = await newAccount(request, "active");
  // A server error is the one answer the real API won't give on demand, and holding the
  // request is the only way to see the loading state.
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  let fail = true;
  await page.route("**/api/log?*", async (route) => {
    await held;
    if (fail) return route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" });
    return route.continue();
  });
  await openAs(page, account, "/rules");
  const decisions = page.getByRole("region", { name: "Recent decisions" });
  await expect(decisions).toHaveAttribute("aria-busy", "true");
  await expect(decisions.getByLabel("Loading the decisions")).toBeVisible();
  release();
  await expect(decisions.getByRole("alert")).toHaveText("The recent decisions couldn't be loaded.");
  fail = false;
  await decisions.getByRole("button", { name: "Try again" }).click();
  await expect(decisions.getByRole("list", { name: "Decisions" }).getByRole("listitem").first()).toBeVisible();
});

for (const scheme of ["light", "dark"] as const) {
  test(`Ground rules follows a ${scheme} system theme`, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await signedInAt(page, request, "active", "/rules");
    const card = page.getByRole("region", { name: "Recent decisions" });
    await expect(card).toBeVisible();
    const background = await card.evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(background).toBe(scheme === "dark" ? "rgb(27, 28, 31)" : "rgb(255, 255, 255)");
    await expect(card).not.toHaveAttribute("data-need", "true");
  });
}
