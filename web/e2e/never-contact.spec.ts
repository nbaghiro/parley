import { expect, test } from "@playwright/test";

import { apiGet, newAccount, openAs, signedInAt } from "./helpers";

/* Settings, Never contact, on the real stack (plan 8 and 10, M4): one block list across email and
   LinkedIn, checked before every send. The active demo account has an unsubscribe and a bounce on
   it, which stay; the recruiter adds and removes their own rows through /api/blocks. */

type BlockRow = { id: string; value: string; reason: string };

test("unsubscribes and bounces are listed and stay; an address added by hand can be removed", async ({ page, request }) => {
  const account = await signedInAt(page, request, "active", "/settings");
  const list = page.getByRole("region", { name: "Never contact" });
  const rows = list.getByRole("list", { name: "Blocked addresses" });
  await expect(rows.getByRole("listitem").filter({ hasText: "ethan.brooks@example.com" })).toContainText("Unsubscribed");
  await expect(rows.getByRole("listitem").filter({ hasText: "bounced.address@example.com" })).toContainText("Bounced");
  await expect(list.getByRole("button", { name: "Remove ethan.brooks@example.com" })).toHaveCount(0);
  await expect(rows.getByText("Stays on the list")).toHaveCount(2);

  const box = list.getByLabel("Email address or LinkedIn profile URL");
  await box.fill("someone");
  await list.getByRole("button", { name: "Add to the list" }).click();
  await expect(list.getByRole("alert")).toHaveText("That isn't an email address or a LinkedIn profile URL (linkedin.com/in/...).");
  await box.fill("ETHAN.BROOKS@example.com");
  await box.press("Enter");
  await expect(list.getByRole("alert")).toHaveText("That's already on the list.");

  const added = page.waitForResponse((r) => r.url().endsWith("/api/blocks") && r.request().method() === "POST");
  await box.fill("  Pat.Quinn@Rival.example ");
  await box.press("Enter");
  const response = await added;
  expect(response.ok(), await response.text()).toBe(true);
  expect(response.request().postDataJSON()).toEqual({ value: "pat.quinn@rival.example" });
  await expect(list.getByRole("status")).toHaveText("pat.quinn@rival.example is on the list. Parley won't contact it.");
  await expect(rows.getByRole("listitem").filter({ hasText: "pat.quinn@rival.example" })).toContainText("Added by you");
  expect((await apiGet<BlockRow[]>(request, account, "/api/blocks")).map((b) => b.value)).toContain("pat.quinn@rival.example");

  // A LinkedIn profile goes on the same list.
  await box.fill("linkedin.com/in/pat-quinn/");
  await box.press("Enter");
  await expect(rows.getByRole("listitem").filter({ hasText: "https://www.linkedin.com/in/pat-quinn" })).toBeVisible();

  await page.reload();
  const again = page.getByRole("region", { name: "Never contact" });
  await expect(again.getByText("pat.quinn@rival.example")).toBeVisible();
  await again.getByRole("button", { name: "Remove pat.quinn@rival.example" }).click();
  await expect(again.getByRole("status")).toHaveText("pat.quinn@rival.example is off the list.", { timeout: 15_000 });
  await expect(again.getByText("pat.quinn@rival.example", { exact: true })).toHaveCount(0);
  expect((await apiGet<BlockRow[]>(request, account, "/api/blocks")).map((b) => b.value)).not.toContain("pat.quinn@rival.example");
});

test("a new recruiter's list is empty, and a failed load offers Try again", async ({ page, request }) => {
  await page.route("**/api/blocks", (route) => (route.request().method() === "GET" ? route.abort("connectionrefused") : route.continue()));
  await signedInAt(page, request, "new", "/settings");
  const list = page.getByRole("region", { name: "Never contact" });
  await expect(list.getByRole("alert")).toHaveText("Parley's server can't be reached. Check your connection and try again.");
  await page.unroute("**/api/blocks");
  await list.getByRole("button", { name: "Try again" }).click();
  await expect(list).toContainText("No one yet. When someone unsubscribes or an email bounces, the address is added here.");
});

test("a failed add keeps what was typed and changes nothing; a failed remove keeps the row", async ({ page, request }) => {
  const account = await signedInAt(page, request, "active", "/settings");
  const list = page.getByRole("region", { name: "Never contact" });
  const rows = list.getByRole("list", { name: "Blocked addresses" });
  await expect(rows.getByRole("listitem").first()).toBeVisible();
  const before = (await apiGet<BlockRow[]>(request, account, "/api/blocks")).map((b) => b.value).sort();

  // The add fails once (a bare 500, so the section's own words show).
  let failedAdd = false;
  await page.route("**/api/blocks", async (route) => {
    if (route.request().method() === "POST" && !failedAdd) {
      failedAdd = true;
      await route.fulfill({ status: 500, json: {} });
      return;
    }
    await route.continue();
  });
  const box = list.getByLabel("Email address or LinkedIn profile URL");
  await box.fill("sam.lee@rival.example");
  await box.press("Enter");
  await expect(list.getByRole("alert")).toHaveText("That couldn't be added. Try again.");
  await expect(box).toHaveValue("sam.lee@rival.example");
  await expect(rows.getByText("sam.lee@rival.example")).toHaveCount(0);
  expect((await apiGet<BlockRow[]>(request, account, "/api/blocks")).map((b) => b.value).sort()).toEqual(before);

  await page.unroute("**/api/blocks");
  await list.getByRole("button", { name: "Add to the list" }).click();
  await expect(list.getByRole("status")).toHaveText("sam.lee@rival.example is on the list. Parley won't contact it.");
  await expect(rows.getByRole("listitem").filter({ hasText: "sam.lee@rival.example" })).toContainText("Added by you");

  // The remove fails once: the row stays and says so.
  let failedRemove = false;
  await page.route("**/api/blocks/*", async (route) => {
    if (route.request().method() === "DELETE" && !failedRemove) {
      failedRemove = true;
      await route.fulfill({ status: 500, json: {} });
      return;
    }
    await route.continue();
  });
  await list.getByRole("button", { name: "Remove sam.lee@rival.example" }).click();
  await expect(list.getByRole("alert")).toHaveText("sam.lee@rival.example couldn't be removed. Try again.");
  await expect(rows.getByRole("listitem").filter({ hasText: "sam.lee@rival.example" })).toBeVisible();
  expect((await apiGet<BlockRow[]>(request, account, "/api/blocks")).map((b) => b.value)).toContain("sam.lee@rival.example");

  await page.unroute("**/api/blocks/*");
  await list.getByRole("button", { name: "Remove sam.lee@rival.example" }).click();
  await expect(list.getByRole("status")).toHaveText("sam.lee@rival.example is off the list.");
  await expect(rows.getByText("sam.lee@rival.example", { exact: true })).toHaveCount(0);
  expect((await apiGet<BlockRow[]>(request, account, "/api/blocks")).map((b) => b.value).sort()).toEqual(before);
});

test("the list shows it's loading until the rows arrive", async ({ page, request }) => {
  const account = await newAccount(request, "active");
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/blocks", async (route) => {
    await held;
    await route.continue();
  });
  await openAs(page, account, "/settings");
  const list = page.getByRole("region", { name: "Never contact" });
  await expect(list).toHaveAttribute("aria-busy", "true");
  await expect(list.getByLabel("Loading the list")).toBeVisible();
  release();
  await expect(list).not.toHaveAttribute("aria-busy", "true");
  await expect(list.getByLabel("Loading the list")).toHaveCount(0);
  await expect(list.getByRole("list", { name: "Blocked addresses" }).getByRole("listitem").filter({ hasText: "ethan.brooks@example.com" })).toBeVisible();
});
