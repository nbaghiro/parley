import { expect, test } from "@playwright/test";

import { API_URL, signedInAt } from "./helpers";

/* Settings on the real stack: the footer and the summary time save through PUT /api/settings
   and come back after a reload, invalid values are refused with a reason under each field, the
   account shows the email from the token, and the theme switch overrides the system. What Parley
   may do on its own moved to Ground rules in M6 (ground-rules.spec.ts). */

test("the footer and the summary time save, and Ground rules' fields are left as they were", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new", "/settings");
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await expect(page.getByLabel("Send at most")).toHaveCount(0);
  const save = page.getByRole("button", { name: "Save changes" }).first();
  await expect(save).toBeDisabled();
  const before = (await (await request.get(`${API_URL}/api/settings`, { headers: { Authorization: `Bearer ${account.token}` } })).json()) as Record<string, unknown>;

  await page.getByLabel("Name", { exact: true }).fill("Avery C. Chen");
  await page.getByLabel("Postal address").fill("100 King St W, Toronto ON");
  await page.getByLabel("Write my summary of the day at").fill("06:45");
  await expect(page.getByText("You have unsaved changes.")).toBeVisible();
  await save.click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." })).toBeVisible();
  await expect(save).toBeDisabled();

  await page.reload();
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Avery C. Chen");
  await expect(page.getByLabel("Postal address")).toHaveValue("100 King St W, Toronto ON");
  await expect(page.getByLabel("Write my summary of the day at")).toHaveValue("06:45");
  const after = (await (await request.get(`${API_URL}/api/settings`, { headers: { Authorization: `Bearer ${account.token}` } })).json()) as Record<string, unknown>;
  expect(after).toMatchObject({ approval: before.approval, daily_limit: before.daily_limit, handoff: before.handoff, brief_at: "06:45" });

  // Today's top bar names the new time and links back here.
  await page.getByRole("link", { name: "Today", exact: true }).first().click();
  await page.getByRole("link", { name: "Daily at 6:45 AM" }).click();
  await expect(page).toHaveURL(/\/settings$/);
});

test("an empty footer name and a summary time that isn't a time are refused in the browser", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/settings");
  const puts: string[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).pathname === "/api/settings" && r.method() === "PUT") puts.push(r.url());
  });
  await page.getByLabel("Name", { exact: true }).fill("   ");
  await page.getByLabel("Write my summary of the day at").fill("7am");
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await expect(page.getByRole("alert").filter({ hasText: "Some rules need a fix" })).toBeVisible();
  await expect(page.getByText("Add the name your emails are signed with.")).toBeVisible();
  await expect(page.getByText("Use a time like 07:00.")).toBeVisible();
  expect(puts).toHaveLength(0);
});

test("Settings points to Ground rules for what Parley may do on its own", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/settings");
  await page.getByRole("main").getByRole("link", { name: "Ground rules", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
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

