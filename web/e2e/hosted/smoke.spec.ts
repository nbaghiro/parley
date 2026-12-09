import { execFileSync } from "node:child_process";
import { randomInt } from "node:crypto";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import { JOB_DESCRIPTION, MARKETING_HEADING, send, todayHeading } from "../helpers";

/* The hosted smoke test (`make hosted-check URL=...`, .docs/testing-plan.md section 3.9): the
   deployed app, end to end through its own screens, with nothing faked. It loads the public
   site, signs up a throwaway address, has Parley draft a search's plan from a description, and
   deletes the account from Settings.

   - The address is hosted-check.<random>@example.com, a reserved domain, so the emailed code
     reaches nobody. scripts/hosted_code.py reads it the way `make neon-check` does on dev, on
     Neon's main branch this time: it overwrites the stored hash with the hash of a code this
     spec picks. If the spec stops early, afterAll removes the address's auth user there.
   - The search is drafted, never started: starting would spend People Data Labs credits, and
     no outreach is ever approved. The plan comes from the hosted API's real model.
   - HOSTED_AUTH=stand-in runs the same spec against a local production build whose API runs
     the sign-in stand-in (every code 000000), so it can be checked without touching Neon. */

const STAND_IN = process.env.HOSTED_AUTH === "stand-in";
const API_DIR = fileURLToPath(new URL("../../../api", import.meta.url));
const EMAIL = `hosted-check.${Date.now().toString(36)}${randomInt(1_000_000).toString(36)}@example.com`;
const NAME = "Hosted Check";
const PASSWORD = `hosted ${randomInt(1_000_000_000)} check`;

function hostedCode(...args: string[]): string {
  return execFileSync("uv", ["run", "--no-sync", "python", "../scripts/hosted_code.py", ...args], {
    cwd: API_DIR,
    encoding: "utf8",
    stdio: ["ignore", "pipe", "inherit"],
  });
}

test.afterAll(() => {
  if (!STAND_IN) hostedCode("cleanup", EMAIL);
});

test("the public site loads, a throwaway recruiter signs up, Parley drafts a plan, and the account is deleted", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();
  const health = await page.request.get("/api/health");
  expect(health.status(), "the API answers through the web origin's /api").toBe(200);

  // Sign up with a password and the emailed code. While the site is invite-only (no
  // VITE_OPEN_SIGNUP), /signup is the request-an-invite form, so the throwaway account is made
  // through the same API routes the sign-up screens call, which stay open for invited people.
  await page.goto("/signup");
  const inviteOnly = new URL(page.url()).pathname === "/invite";
  let code = "000000";
  const plant = () => {
    if (!STAND_IN) {
      code = String(randomInt(100_000, 1_000_000));
      hostedCode("plant", EMAIL, code);
    }
  };
  if (inviteOnly) {
    await expect(page.getByLabel(/What's your work email/)).toBeVisible();
    const signUp = await page.request.post("/api/auth/sign-up", { data: { name: NAME, email: EMAIL, password: PASSWORD } });
    expect(signUp.ok(), await signUp.text()).toBe(true);
    plant();
    const verify = await page.request.post("/api/auth/verify", { data: { email: EMAIL, code } });
    expect(verify.ok(), await verify.text()).toBe(true);
    await page.goto("/");
  } else {
    await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
    await expect(page.getByText("Local build")).toHaveCount(0);
    await page.getByLabel("Name").fill(NAME);
    await page.getByLabel("Work email").fill(EMAIL);
    await page.getByLabel("Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
    plant();
    await page.getByLabel("Code").fill(code);
    await page.getByRole("button", { name: "Create account" }).click();
  }
  await expect(todayHeading(page, NAME)).toBeVisible();

  // A search's plan from a pasted description. It's left as a draft.
  await page.goto("/new");
  await send(page, JOB_DESCRIPTION, "Job description");
  await expect(page).toHaveURL(/\/searches\/[^/?]+$/);
  await expect(page.getByRole("region", { name: /^Plan: / }).first()).toBeVisible();
  await expect(page.getByTestId("status-line")).toHaveText(/^Draft/);

  // Delete the account from Settings, which signs out; the password no longer signs in.
  await page.goto("/settings");
  await expect(page.getByTestId("account-email")).toHaveText(EMAIL);
  await page.getByRole("button", { name: "Delete account" }).click();
  await page.getByLabel(`Type ${EMAIL} to confirm`).fill(EMAIL);
  await page.getByRole("button", { name: "Delete my account" }).click();
  await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();
  await page.goto("/signin");
  await page.getByLabel("Email", { exact: true }).fill(EMAIL);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveText("That email and password don't match.");
});
