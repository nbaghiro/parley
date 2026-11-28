import { expect, test } from "@playwright/test";

import { API_URL, signedInAt } from "./helpers";

/* Settings on the real stack: the rules save through PUT /api/settings and come back after a
   reload, invalid values are refused with a reason under each field (in the browser, and by the
   API for anything that gets past it), the account shows the email from the token, and the theme
   switch overrides the system. */

test("rules save and are still there after a reload", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/settings");
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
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
  await page.getByLabel("Name", { exact: true }).fill("Avery C. Chen");
  await page.getByLabel("Postal address").fill("100 King St W, Toronto ON");
  await page.getByLabel("Write my summary of the day at").fill("06:45");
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
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Avery C. Chen");
  await expect(page.getByLabel("Postal address")).toHaveValue("100 King St W, Toronto ON");
  await expect(page.getByLabel("Write my summary of the day at")).toHaveValue("06:45");
  const rules = page.getByLabel(/^Hand-off rule \d+$/);
  await expect(rules.last()).toHaveValue("asks about visa sponsorship");

  // Today reads the saved approval mode.
  await page.getByRole("link", { name: "Today", exact: true }).first().click();
  await expect(page.getByText("You approve each intro, and follow-ups send on schedule")).toBeVisible();
});

test("invalid rules are refused in the browser with the reason under each field", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/settings");
  const puts: string[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).pathname === "/api/settings" && r.method() === "PUT") puts.push(r.url());
  });
  await page.getByLabel("Send at most").fill("0");
  await page.getByLabel("Don't send between").fill("25:00");
  await page.getByLabel("Name", { exact: true }).fill("   ");
  await page.getByLabel("Write my summary of the day at").fill("7am");
  await page.getByRole("button", { name: "Save changes" }).first().click();

  await expect(page.getByRole("alert").filter({ hasText: "Some rules need a fix" })).toHaveText(
    "Some rules need a fix before they can be saved.",
  );
  await expect(page.getByText("Use a whole number from 1 to 200.")).toBeVisible();
  await expect(page.getByLabel("Send at most")).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByText("Use a time like 19:00.")).toBeVisible();
  await expect(page.getByLabel("Don't send between")).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByText("Add the name your emails are signed with.")).toBeVisible();
  await expect(page.getByText("Use a time like 07:00.")).toBeVisible();
  expect(puts).toHaveLength(0);

  await page.reload();
  await expect(page.getByLabel("Send at most")).toHaveValue("40");
  await expect(page.getByLabel("Don't send between")).toHaveValue("19:00");
});

test("quiet hours that start and end at the same time mean none, and save", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new", "/settings");
  await page.getByLabel("Don't send between").fill("08:00");
  await page.getByLabel("and", { exact: true }).fill("08:00");
  await expect(page.getByText("The same start and end mean no quiet hours, so emails send at any time of day.")).toBeVisible();
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." })).toBeVisible();
  const saved = await (await request.get(`${API_URL}/api/settings`, { headers: { Authorization: `Bearer ${account.token}` } })).json();
  expect(saved.quiet_hours).toMatchObject({ from: "08:00", to: "08:00" });
});

test("a duplicate hand-off rule is saved once, and an emptied one is dropped", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/settings");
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
  const account = await signedInAt(page, request, "new", "/settings");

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
  await signedInAt(page, request, "new", "/settings");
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

test("the account shows the address from sign-in and no password", async ({ page, request }) => {
  const account = await signedInAt(page, request, "active", "/settings");
  await expect(page.getByTestId("account-email")).toHaveText(account.email);
  await expect(page.getByText("there's no password to change here")).toBeVisible();
  await expect(page.getByLabel(/password/i)).toHaveCount(0);
});

test("signing out from Settings returns to sign in", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/settings");
  await page.getByRole("main").getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/signin$/);
});

test("the theme switch overrides the system and is remembered", async ({ page, request }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await signedInAt(page, request, "new", "/settings");
  await page.getByRole("button", { name: "Dark" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: "Light" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.emulateMedia({ colorScheme: "dark" });
  await page.getByRole("button", { name: "System" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});
