import { expect, test } from "@playwright/test";

for (const scheme of ["light", "dark"] as const) {
  test(`the empty page follows a ${scheme} system theme`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Parley" })).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
  });
}

test("the theme switch overrides the system and is remembered", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/");
  await page.getByRole("button", { name: "Dark" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});
