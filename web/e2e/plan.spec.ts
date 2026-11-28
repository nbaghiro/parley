import { expect, test, type Locator, type Page } from "@playwright/test";

import { API_URL, JOB_DESCRIPTION, createSearch, newAccount, onDraftSearch, openAs, planCard, send, signedInAt, thread } from "./helpers";

/* The plan card on the real stack (plan 5): every section's editor with edit_section, the checks
   before saving, Escape and Ctrl+Enter, the API refusing a change, Start (and Start refused while
   the plan isn't ready), and the card in both themes. The drafting demo account has a plan card
   in its thread from the start, so these specs don't depend on a model reply. */

const TITLE = "Senior Backend Engineer, Payments";

function section(card: Locator, name: string): Locator {
  return card.getByRole("region", { name, exact: true });
}

async function save(page: Page, card: Locator): Promise<void> {
  const act = page.waitForResponse((r) => r.url().endsWith("/api/act") && r.request().method() === "POST");
  await card.getByRole("button", { name: "Save" }).click();
  expect((await act).status()).toBe(200);
}

test("each section of the plan can be edited on the card and stays changed", async ({ page, request }) => {
  const { search } = await onDraftSearch(page, request);
  const card = planCard(page, TITLE).first();

  // Role
  await card.getByRole("button", { name: "Edit role" }).click();
  await card.getByLabel("Salary").fill("$175k to $200k CAD");
  await card.getByLabel("Location").fill("Toronto");
  await save(page, card);
  await expect(section(card, "Role")).toContainText("$175k to $200k CAD");
  await expect(section(card, "Role")).toContainText(/You, \w{3} \d+/);

  // Objective
  await card.getByRole("button", { name: "Edit objective" }).click();
  await card.getByLabel("What this search should achieve").fill("Hire two engineers for ledger and payouts by March.");
  await save(page, card);
  await expect(section(card, "Objective")).toContainText("Hire two engineers for ledger and payouts by March.");

  // Who to look for: one per line, blanks and repeats dropped.
  await card.getByRole("button", { name: "Edit who to look for" }).click();
  await card.getByLabel("Must have").fill("Payments or ledger systems\nGo or Java\n\nKafka\ngo or java");
  await card.getByLabel("Never contact").fill("Current Northwind employees");
  await save(page, card);
  await expect(section(card, "Who to look for").getByRole("listitem")).toContainText(["Payments or ledger systems", "Go or Java", "Kafka"]);
  await expect(section(card, "Who to look for")).toContainText("Current Northwind employees");

  // How I'll score: add a line, remove one, change a weight.
  await card.getByRole("button", { name: "Edit how i'll score" }).click();
  await card.getByRole("button", { name: "Remove line 4" }).click();
  await card.getByRole("button", { name: "Add line" }).click();
  await card.getByLabel("Rubric line 4").fill("Mentoring");
  await card.getByLabel("Weight for line 4").fill("15");
  await expect(card.getByText(/Weights add up to\s*100/)).toBeVisible();
  await save(page, card);
  await expect(section(card, "How I'll score")).toContainText("Mentoring");
  await expect(section(card, "How I'll score")).not.toContainText("Location fit");

  // Fit line
  await card.getByRole("button", { name: "Edit fit line" }).click();
  await card.getByLabel("Propose people scoring at or above").fill("85");
  await save(page, card);
  await expect(section(card, "Fit line")).toContainText("People scoring 85 or above are proposed to you.");

  // Sequence: a LinkedIn step, kept in day order.
  await card.getByRole("button", { name: "Edit sequence" }).click();
  await card.getByRole("button", { name: "Add step" }).click();
  await card.getByLabel("Day for step 3").fill("2");
  await card.getByLabel("Channel for step 3").selectOption("linkedin");
  await card.getByLabel("Label for step 3").fill("Connection note");
  await save(page, card);
  await expect(section(card, "Sequence").getByRole("listitem")).toHaveText([/Day 0\s*Intro/, /Day 2\s*Connection note/, /Day 4\s*Follow-up/]);

  // Hand off when
  await card.getByRole("button", { name: "Edit hand off when" }).click();
  await card.getByLabel("Hand off when the person").fill("asks about pay\nasks about visas");
  await save(page, card);
  await expect(section(card, "Hand off when")).toContainText("asks about visas");

  // Everything above was stored: a reload shows it, and About this search agrees.
  await page.reload();
  const again = planCard(page, TITLE).first();
  await expect(section(again, "Fit line")).toContainText("People scoring 85 or above are proposed to you.");
  await expect(section(again, "Objective")).toContainText("Hire two engineers for ledger and payouts by March.");
  await page.getByRole("button", { name: new RegExp(search.title) }).first().click();
  const panel = page.getByRole("complementary", { name: "About this search" });
  await expect(panel).toContainText("Hire two engineers for ledger and payouts by March.");
  await expect(panel.getByRole("region", { name: "Must have" })).toContainText("Kafka");
});

test("a section is checked before it's saved, and Escape and Ctrl+Enter work in the editor", async ({ page, request }) => {
  await onDraftSearch(page, request);
  const card = planCard(page, TITLE).first();

  await card.getByRole("button", { name: "Edit fit line" }).click();
  const line = card.getByLabel("Propose people scoring at or above");
  await line.fill("120");
  await card.getByRole("button", { name: "Save" }).click();
  await expect(card.getByRole("alert")).toHaveText("The fit line is a whole number from 0 to 100.");
  // While one section is open the others can't be, and Start waits.
  await expect(card.getByRole("button", { name: "Edit role" })).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Start search" })).toBeDisabled();

  await line.press("Escape");
  await expect(line).toHaveCount(0);
  await expect(section(card, "Fit line")).toContainText("People scoring 80 or above");

  await card.getByRole("button", { name: "Edit role" }).click();
  await card.getByLabel("Title").fill("   ");
  await card.getByLabel("Title").press("Control+Enter");
  await expect(card.getByRole("alert")).toHaveText("Give the role a title.");
  await card.getByLabel("Title").fill("Staff Backend Engineer, Payments");
  const act = page.waitForResponse((r) => r.url().endsWith("/api/act"));
  await card.getByLabel("Title").press("Control+Enter");
  expect((await act).status()).toBe(200);
  await expect(section(card, "Role")).toContainText("Staff Backend Engineer, Payments");

  await card.getByRole("button", { name: "Edit how i'll score" }).click();
  for (let i = 4; i >= 1; i--) await card.getByRole("button", { name: `Remove line ${i}` }).click();
  await card.getByRole("button", { name: "Save" }).click();
  await expect(card.getByRole("alert")).toHaveText("Add at least one line to score against.");
  await card.getByRole("button", { name: "Cancel" }).click();
  await expect(section(card, "How I'll score")).toContainText("Payments or ledger experience");
});

test("the API's refusal of a change is shown on the card", async ({ page, request }) => {
  await onDraftSearch(page, request);
  const card = planCard(page, TITLE).first();
  // A value the API refuses but the card's own checks let through: a step on day 0 with an
  // unknown channel can't be typed, so the request is changed on its way out instead.
  await page.route("**/api/act", async (route) => {
    const body = route.request().postDataJSON() as { args: { value: unknown } };
    await route.continue({ postData: JSON.stringify({ ...body, args: { section: "sequence", value: [{ day: 0, channel: "fax" }] } }) });
  });
  await card.getByRole("button", { name: "Edit sequence" }).click();
  await card.getByRole("button", { name: "Save" }).click();
  // The API's own message (api/app/cards/plan.py), made a sentence by describeError.
  await expect(card.getByRole("alert")).toHaveText("sequence.0.channel: Input should be 'email' or 'linkedin'.");
  await expect(card.getByRole("form", { name: "Edit sequence" })).toBeVisible();
});

/** Fails the next POST /api/act with a 500 and lets every later one through. */
async function failNextAct(page: Page): Promise<void> {
  let failed = false;
  await page.route("**/api/act", (route) => {
    if (failed) return route.continue();
    failed = true;
    return route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" });
  });
}

test("when a section can't be saved the editor stays open with the change, and Save works again", async ({ page, request }) => {
  await onDraftSearch(page, request);
  const card = planCard(page, TITLE).first();
  await failNextAct(page);
  await card.getByRole("button", { name: "Edit objective" }).click();
  const field = card.getByLabel("What this search should achieve");
  await field.fill("Hire a payments lead by June.");
  await card.getByRole("button", { name: "Save" }).click();
  await expect(card.getByRole("alert")).toHaveText("That change couldn't be saved. Try again.");
  await expect(card.getByRole("form", { name: "Edit objective" })).toBeVisible();
  await expect(field).toHaveValue("Hire a payments lead by June.");

  await save(page, card);
  await expect(card.getByRole("form", { name: "Edit objective" })).toHaveCount(0);
  await expect(section(card, "Objective")).toContainText("Hire a payments lead by June.");
  await page.reload();
  await expect(section(planCard(page, TITLE).first(), "Objective")).toContainText("Hire a payments lead by June.");
});

test("when Start fails the card says so and a second click takes the plan live", async ({ page, request }) => {
  await onDraftSearch(page, request);
  const card = planCard(page, TITLE).first();
  await failNextAct(page);
  const start = card.getByRole("button", { name: "Start search" });
  await start.click();
  await expect(card.getByRole("alert")).toHaveText("The search couldn't be started. Try again.");
  await expect(start).toBeEnabled();
  await expect(card.getByText("Nothing runs until you start it.")).toBeVisible();

  await start.click();
  await expect(card.getByText("Live", { exact: true })).toBeVisible();
  await expect(card.getByRole("alert")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
});

test("Start search takes the plan live and the page follows", async ({ page, request }) => {
  const { search } = await onDraftSearch(page, request);
  const card = planCard(page, TITLE).first();
  await expect(card.getByText("Nothing runs until you start it.")).toBeVisible();
  await card.getByRole("button", { name: "Start search" }).click();
  await expect(card.getByText("Live", { exact: true })).toBeVisible();
  await expect(card.getByRole("button", { name: "Start search" })).toHaveCount(0);
  await expect(card.getByText("Started. Change any section and Parley uses it from the next run.")).toBeVisible();
  // The top bar now offers Pause, and its chip says Live.
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
  await expect(page.getByRole("button", { name: new RegExp(`${search.title}.*Live`) })).toBeVisible();
  // Pause and resume from the top bar.
  await page.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByRole("button", { name: "Resume" })).toBeVisible();
  await expect(card.getByText("Paused. Start it again when you're ready.")).toBeVisible();
  await page.getByRole("button", { name: "Resume" }).click();
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
});

test("Start waits until the plan has a title and a rubric", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  const search = await createSearch(request, account);
  await openAs(page, account, `/searches/${search.id}`);
  await expect(page.getByText("Nothing here yet.")).toBeVisible();
  // FakeLLM's Planner shows the plan when asked for it.
  await send(page, "Show me the plan");
  const card = planCard(page, "New search");
  await expect(card).toBeVisible();
  await expect(card.getByRole("button", { name: "Start search" })).toBeDisabled();
  await expect(card.getByText("Before starting: Add the job title. Add at least one rubric line.")).toBeVisible();
});

test("a plan written from a description can be started from chat", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  const search = await createSearch(request, account);
  await openAs(page, account, `/searches/${search.id}`);
  await send(page, JOB_DESCRIPTION);
  await expect(planCard(page, "Staff Data Engineer")).toBeVisible();
  // The first reply may still be streaming; send() waits for the composer to be free.
  await send(page, "Go ahead and start it");
  await expect(thread(page).getByText("Started. I'll look for people and show you who clears the bar.")).toBeVisible();
  await expect(planCard(page, "Staff Data Engineer").first().getByText("Live", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
});

test("a paused search's stored notice resends its message, and Start on the paused plan takes it live", async ({ page, request }) => {
  await signedInAt(page, request, "active");
  await page.getByRole("navigation", { name: "Searches" }).getByRole("link", { name: /^Staff Product Designer/ }).click();
  await expect(page.getByRole("button", { name: /Staff Product Designer.*Paused/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Resume" })).toBeVisible();
  // The paused search's one suggestion sits above the composer (a closed search has none:
  // conversation.spec.ts checks the same row is empty there).
  const chips = page.getByLabel("Message Parley").locator("xpath=ancestor::form[1]/..").locator(":scope > div button");
  await expect(chips).toHaveText(["What are the must-haves?"]);

  // The notice was stored by an earlier, failed reply (api/app/demo.py), not raised in this page.
  const notice = thread(page).locator('[data-card="notice"]');
  await expect(notice).toHaveCount(1);
  await expect(notice).toContainText("Parley couldn't finish this reply. Your message is saved, so you can try again.");
  await expect(notice).toHaveAttribute("data-need", "true");
  await expect(notice).toHaveCSS("border-top-color", "rgb(239, 223, 174)");
  const resend = page.waitForRequest((r) => r.url().endsWith("/api/messages") && r.method() === "POST");
  await notice.getByRole("button", { name: "Try again" }).click();
  const body = (await resend).postDataJSON() as { body: string; search_id: string };
  expect(body.body).toBe("Can you tighten the rubric so design systems work counts for more?");
  await expect(notice.getByText("Resolved")).toBeVisible();
  await expect(notice).not.toHaveAttribute("data-need", "true");

  // The paused plan offers Start, with the same checks as a draft.
  await send(page, "Show me the plan");
  const card = planCard(page, "Staff Product Designer").last();
  await expect(card).toBeVisible();
  await expect(card.getByText("Paused. Start it again when you're ready.")).toBeVisible();
  const start = card.getByRole("button", { name: "Start search" });
  await expect(start).toBeEnabled();
  await start.click();
  await expect(card.getByText("Live", { exact: true })).toBeVisible();
  await expect(card.getByRole("button", { name: "Start search" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Staff Product Designer.*Live/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Resume" })).toHaveCount(0);
});

test("a paused plan that isn't ready says what's missing before Start", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  const search = await createSearch(request, account);
  await openAs(page, account, `/searches/${search.id}`);
  await send(page, JOB_DESCRIPTION);
  const card = planCard(page, "Staff Data Engineer").first();
  await card.getByRole("button", { name: "Start search" }).click();
  await page.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByRole("button", { name: "Resume" })).toBeVisible();
  // Remove every rubric line from the paused plan through the API, then read the card again.
  const removed = await request.post(`${API_URL}/api/act`, {
    headers: { Authorization: `Bearer ${account.token}` },
    data: { verb: "edit_section", ref: `plan:search:${search.id}`, args: { section: "rubric", value: [] } },
  });
  expect(removed.status(), await removed.text()).toBe(200);
  await page.reload();
  const paused = planCard(page, "Staff Data Engineer").first();
  await expect(paused.getByText(/^Before starting: /)).toBeVisible();
  await expect(paused.getByRole("button", { name: "Start search" })).toBeDisabled();
});

for (const scheme of ["light", "dark"] as const) {
  test(`the plan card follows a ${scheme} system theme`, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await onDraftSearch(page, request);
    const card = planCard(page, TITLE).first();
    const background = await card.evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(background).toBe(scheme === "dark" ? "rgb(27, 28, 31)" : "rgb(255, 255, 255)");
  });
}
