import { expect, test, type Page } from "@playwright/test";

import type { Me, SearchSummary } from "../src/lib/api/endpoints";

/* These flows fake the API at the network layer, so they run with only the dev server up. The
   full sign-up to Today flow against the real API and Mailpit belongs to the M1 demo. */

/* Typed against schema.d.ts, so a change to the API's shapes fails `tsc` here as well. */
const AVERY: Me = {
  user: {
    id: "u1",
    email: "avery@northwind.example",
    name: "Avery Chen",
    verified: true,
    created_at: "2026-11-27T10:00:00Z",
  },
  rules: {
    approval: "every_message",
    daily_limit: 40,
    quiet_hours: { from: "19:00", to: "08:00", tz: "America/Toronto" },
    handoff: ["asks about pay", "asks to speak to a person", "wants to reschedule"],
    footer: { name: "Avery Chen", address: "" },
    brief_at: "07:00",
  },
  connections: [],
};
const NO_SEARCHES: SearchSummary[] = [];

async function fakeApi(page: Page, signedIn: { value: boolean }) {
  await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    const url = new URL(route.request().url());
    const key = `${route.request().method()} ${url.pathname}`;
    const json = (status: number, body: unknown) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    switch (key) {
      case "GET /api/me":
        return signedIn.value ? json(200, AVERY) : json(401, { detail: { code: "unauthenticated", message: "Please sign in to continue." } });
      case "POST /api/login":
        signedIn.value = true;
        return json(200, AVERY);
      case "POST /api/logout":
        signedIn.value = false;
        return route.fulfill({ status: 204 });
      case "GET /api/searches":
        return json(200, NO_SEARCHES);
      case "GET /api/settings":
        return json(200, AVERY.rules);
      default:
        return json(404, { detail: "Not Found" });
    }
  });
}

for (const scheme of ["light", "dark"] as const) {
  test(`sign-in follows a ${scheme} system theme`, async ({ page }) => {
    await fakeApi(page, { value: false });
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto("/");
    await expect(page).toHaveURL(/\/signin$/);
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
  });
}

test("a recruiter signs in and lands on Today", async ({ page }) => {
  await fakeApi(page, { value: false });
  await page.goto("/");
  await page.getByLabel("Email").fill("avery@northwind.example");
  await page.getByLabel("Password").fill("correct horse");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "What should we work on, Avery?" })).toBeVisible();
});

test("the theme switch in Settings overrides the system and is remembered", async ({ page }) => {
  await fakeApi(page, { value: true });
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/settings");
  await page.getByRole("button", { name: "Dark" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});
