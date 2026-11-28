import { expect, test } from "@playwright/test";

import { signedInAt } from "./helpers";

/* Settings, People search (M3) on the real stack: the recruiter's People Data Labs and Apollo
   keys. The API runs with fake providers (api/app/providers/fake_people.py): a key starting with
   "bad" is refused, any other is accepted. Keys are never shown again once saved. */

test("a new recruiter connects People Data Labs, and a refused key says so", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/settings");
  const pdl = page.getByRole("region", { name: "People Data Labs" });
  await expect(pdl.getByTestId("pdl-status")).toHaveText("Not connected");
  const box = pdl.getByLabel("People Data Labs API key");
  await expect(box).toHaveAttribute("type", "password");
  await expect(pdl.getByRole("button", { name: "Save key" })).toBeDisabled();

  // Checked before it's sent.
  await box.fill("abc 123");
  await pdl.getByRole("button", { name: "Save key" }).click();
  await expect(pdl.getByRole("alert")).toHaveText("A key has no spaces. Check that only the key was copied.");

  // Refused by the provider.
  await box.fill("bad_0123456789abcdef");
  const refused = page.waitForResponse((r) => r.url().endsWith("/api/connections/pdl") && r.request().method() === "PUT");
  await box.press("Enter");
  expect((await refused).ok()).toBe(false);
  await expect(pdl.getByRole("alert")).toBeVisible();
  await expect(pdl.getByTestId("pdl-status")).toHaveText("Not connected");

  // Accepted.
  await box.fill("pdl_e2e_0123456789abcdef");
  await pdl.getByRole("button", { name: "Save key" }).click();
  await expect(pdl.getByRole("status")).toHaveText("People Data Labs is connected.");
  await expect(pdl.getByTestId("pdl-status")).toHaveText(/^Connected/);
  await expect(pdl.getByLabel("People Data Labs API key")).toHaveCount(0);
  await expect(page.getByText("pdl_e2e_0123456789abcdef")).toHaveCount(0);

  // Stored: a reload shows it connected, and Apollo is still separate.
  await page.reload();
  await expect(page.getByRole("region", { name: "People Data Labs" }).getByTestId("pdl-status")).toHaveText(/^Connected/);
  await expect(page.getByRole("region", { name: "Apollo" }).getByTestId("apollo-status")).toHaveText("Not connected");
});

test("a connected key can be replaced, the editor cancelled with Escape, and the key removed", async ({ page, request }) => {
  await signedInAt(page, request, "active", "/settings");
  const pdl = page.getByRole("region", { name: "People Data Labs" });
  // The active demo account has People Data Labs connected.
  await expect(pdl.getByTestId("pdl-status")).toHaveText(/^Connected/);

  await pdl.getByRole("button", { name: "Replace key" }).click();
  const box = pdl.getByLabel("People Data Labs API key");
  await box.fill("pdl_e2e_replace_0123456789");
  await box.press("Escape");
  await expect(box).toHaveCount(0);
  await expect(pdl.getByRole("button", { name: "Replace key" })).toBeVisible();

  await pdl.getByRole("button", { name: "Replace key" }).click();
  await pdl.getByLabel("People Data Labs API key").fill("pdl_e2e_replace_0123456789");
  await pdl.getByRole("button", { name: "Save key" }).click();
  await expect(pdl.getByRole("status")).toHaveText("People Data Labs is connected.");

  await pdl.getByRole("button", { name: "Remove" }).click();
  await expect(pdl.getByRole("status")).toHaveText("People Data Labs is disconnected. Searches no longer use it.");
  await expect(pdl.getByTestId("pdl-status")).toHaveText("Not connected");
  await page.reload();
  await expect(page.getByRole("region", { name: "People Data Labs" }).getByTestId("pdl-status")).toHaveText("Not connected");
});

test("Apollo connects on its own, and a failed load offers Try again", async ({ page, request }) => {
  // Every load fails until the route is lifted (development mounts effects twice).
  await page.route("**/api/connections", (route) => route.abort("connectionrefused"));
  await signedInAt(page, request, "new", "/settings");
  // The Gmail card (above) and the provider keys each offer Try again.
  const gmail = page.getByRole("region", { name: "Gmail" });
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(2);
  await expect(gmail.getByRole("button", { name: "Try again" })).toBeVisible();
  await page.unroute("**/api/connections");
  await page.getByRole("button", { name: "Try again" }).last().click();
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(1);
  await gmail.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);

  const apollo = page.getByRole("region", { name: "Apollo" });
  await apollo.getByLabel("Apollo API key").fill("apollo_e2e_0123456789abcdef");
  await apollo.getByRole("button", { name: "Save key" }).click();
  await expect(apollo.getByTestId("apollo-status")).toHaveText(/^Connected/);
  await expect(page.getByRole("region", { name: "People Data Labs" }).getByTestId("pdl-status")).toHaveText("Not connected");
});

test("the section follows the dark theme", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/settings");
  const card = page.getByRole("region", { name: "People Data Labs" }).locator("xpath=..");
  await expect(card).toBeVisible();
  expect(await card.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgb(255, 255, 255)");
  await page.getByRole("button", { name: "Dark" }).click();
  await expect.poll(() => card.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgb(27, 28, 31)");
});
