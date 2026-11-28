import { expect, test } from "@playwright/test";

import { MARKETING_HEADING } from "./helpers";

/* The marketing page at "/" for signed-out visitors, on the real stack. */

test("a signed-out visitor sees the marketing page with the product demo", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();
  await expect(page.getByRole("button", { name: "Pause demo" })).toBeVisible();
  await page.getByRole("button", { name: "Pause demo" }).click();
  await expect(page.getByRole("button", { name: "Play demo" })).toBeVisible();
});

test("the marketing page links to sign-up and sign-in, and back home", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("banner").getByRole("link", { name: "Create an account" }).click();
  await expect(page).toHaveURL(/\/signup$/);
  await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
  await page.getByRole("link", { name: "Parley home" }).click();
  await expect(page).toHaveURL(/\/$/);
  await page.getByRole("banner").getByRole("link", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/signin$/);
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
});

for (const scheme of ["light", "dark"] as const) {
  test(`the marketing page and sign-in stay light under a ${scheme} system theme`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto("/");
    const heading = page.getByRole("heading", { name: MARKETING_HEADING });
    await expect(heading).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
    await expect(page.locator("main").locator("xpath=..")).toHaveAttribute("data-theme", "light");

    await page.goto("/signin");
    const signIn = page.getByRole("heading", { name: "Sign in", exact: true });
    await expect(signIn).toBeVisible();
    await expect(page.locator('div[data-theme="light"]').filter({ has: signIn })).toHaveCount(1);
  });
}
