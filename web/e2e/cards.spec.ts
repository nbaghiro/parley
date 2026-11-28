import { expect, test } from "@playwright/test";

import { signedInAt } from "./helpers";

/* The card gallery (/dev/cards): every card type from fixtures in both themes, with each card's
   actions working on a local copy. */

const SECTIONS = ["Plan, draft", "Plan, live", "Plan, not ready", "File", "Notice, needs you", "Notice, error", "Notice, resolved", "Unknown type"];

test("the gallery shows every card in the light and dark themes", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/dev/cards");
  await expect(page.getByRole("heading", { name: "Cards", level: 1 })).toBeVisible();
  for (const name of SECTIONS) {
    const section = page.getByRole("region", { name, exact: true });
    await expect(section.getByRole("group", { name: `${name}, light` })).toBeVisible();
    await expect(section.getByRole("group", { name: `${name}, dark` })).toBeVisible();
  }
  const dark = page.getByRole("group", { name: "Plan, draft, dark" }).locator('[data-card="plan"]');
  const light = page.getByRole("group", { name: "Plan, draft, light" }).locator('[data-card="plan"]');
  expect(await dark.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgb(27, 28, 31)");
  expect(await light.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgb(255, 255, 255)");
  // Amber only for the notice that waits on the recruiter.
  const need = page.getByRole("group", { name: "Notice, needs you, light" }).locator('[data-card="notice"]');
  expect(await need.evaluate((el) => getComputedStyle(el).borderTopColor)).toBe("rgb(239, 223, 174)");
});

test("each card's actions work in the gallery", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/dev/cards");
  const plan = page.getByRole("group", { name: "Plan, draft, light" });
  await plan.getByRole("button", { name: "Edit objective" }).click();
  await plan.getByLabel("What this search should achieve").fill("Hire one engineer by January.");
  await plan.getByRole("button", { name: "Save" }).click();
  await expect(plan).toContainText("Hire one engineer by January.");
  await plan.getByRole("button", { name: "Start search" }).click();
  await expect(plan.getByText("Live", { exact: true })).toBeVisible();

  await expect(page.getByRole("group", { name: "Plan, not ready, light" }).getByRole("button", { name: "Start search" })).toBeDisabled();

  const file = page.getByRole("group", { name: "File, dark" });
  await file.getByRole("button", { name: "Open" }).click();
  await expect(file).toContainText("Build payout scheduling and reconciliation");

  const notice = page.getByRole("group", { name: "Notice, needs you, light" });
  await notice.getByRole("button", { name: "Try again" }).click();
  await expect(notice.getByText("Resolved")).toBeVisible();

  const unknown = page.getByRole("group", { name: "Unknown type, light" });
  await expect(unknown.getByText("This card can't be shown here yet.")).toBeVisible();
  await unknown.getByRole("link", { name: "People" }).click();
  await expect(page).toHaveURL(/\/searches\/fixture-draft$/);
  await expect(page.getByRole("heading", { name: "Search not found" })).toBeVisible();
});
