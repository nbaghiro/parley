import { expect, test, type Page } from "@playwright/test";

import { newAccount, signOutFromSettings, todayHeading, uniqueEmail } from "../helpers";

/* The production sign-in screens (CodeAuth, GoogleButton), served on :8035 with
   VITE_AUTH_PROVIDER=fake-neon: the same NeonAuthClient interface the real adapter implements,
   with a verified code minting a token from the e2e API's dev issuer. So the screens, the
   routing and the API are real, and only Neon's side is a stand-in (src/lib/auth/fakeNeon.ts).
   The fake's code is always 424242, 000000 has expired, +ratelimited / +unreachable addresses
   fail the way Neon does, a +resendfails address gets one code and no more, and a count under
   GOOGLE_FAILS_KEY fails that many Google clicks. */

const CODE = "424242";
const SESSION_KEY = "parley.fake-neon.session";
/** FAKE_GOOGLE_FAILS_KEY in src/lib/auth/fakeNeon.ts. */
const GOOGLE_FAILS_KEY = "parley.fake-neon.google-fails";

async function requestCode(page: Page, email: string, name?: string): Promise<void> {
  if (name !== undefined) await page.getByLabel("Name").fill(name);
  await page.getByLabel(name !== undefined ? "Work email" : "Email", { exact: true }).fill(email);
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await expect(page.getByText(`We sent a 6-digit code to ${email}`)).toBeVisible();
}

test("a new address signs up with a code and lands on Today", async ({ page }) => {
  const email = uniqueEmail("neon.signup");
  await page.goto("/signup");
  await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
  await expect(page.getByText("Development sign-in")).toHaveCount(0);
  await requestCode(page, email, "Quinn Alvarez");
  await page.getByLabel("Code").fill(CODE);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(todayHeading(page, "Quinn Alvarez")).toBeVisible();
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toContainText(email);
  await expect(page.getByText("Nothing needs you right now")).toBeVisible();
});

test("an existing recruiter signs in with a code and returns to the page they asked for", async ({ page, request }) => {
  const account = await newAccount(request, "active");
  await page.goto("/settings");
  await expect(page).toHaveURL(/\/signin\?next=%2Fsettings$/);
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
  await requestCode(page, account.email);
  // A pasted code with a space in it still works.
  await page.getByLabel("Code").fill("424 242");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByTestId("account-email")).toHaveText(account.email);
});

test("a wrong or expired code is refused with Neon's reason, and the right one still works", async ({ page }) => {
  const email = uniqueEmail("neon.wrong");
  await page.goto("/signin");
  await requestCode(page, email);

  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByText("Enter the code from the email.")).toBeVisible();
  await page.getByLabel("Code").fill("123");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByText("The code has 6 digits.")).toBeVisible();

  await page.getByLabel("Code").fill("111111");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByText("That code isn't right. Check the email and try again, or send a new code.")).toBeVisible();
  await page.getByLabel("Code").fill("000000");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByText("That code has expired. Send a new one.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();

  await page.getByLabel("Code").fill(CODE);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toContainText(email);
});

test("sending a new code waits out the cooldown, counting down", async ({ page }) => {
  await page.clock.install();
  const email = uniqueEmail("neon.resend");
  await page.goto("/signin");
  await requestCode(page, email);
  const resend = page.getByRole("button", { name: /^Send a new code/ });
  await expect(resend).toHaveText("Send a new code in 30s");
  await expect(resend).toBeDisabled();

  await page.clock.fastForward(10_000);
  await expect(resend).toHaveText("Send a new code in 20s");
  await expect(resend).toBeDisabled();

  await page.clock.fastForward(21_000);
  await expect(resend).toHaveText("Send a new code");
  await expect(resend).toBeEnabled();
  await resend.click();
  await expect(page.getByText(`A new code is on its way to ${email}.`)).toBeVisible();
  await expect(resend).toHaveText("Send a new code in 30s");
  await expect(resend).toBeDisabled();
});

test("Neon's refusals and outages are explained, and the address can be changed", async ({ page }) => {
  await page.goto("/signin");
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByText("Enter your email address.")).toBeVisible();
  await page.getByLabel("Email", { exact: true }).fill("avery");
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByText("Enter a valid email address, like avery@company.com.")).toBeVisible();

  await page.getByLabel("Email", { exact: true }).fill("busy+ratelimited@example.com");
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByText("Too many attempts. Wait a minute, then try again.")).toBeVisible();
  await page.getByLabel("Email", { exact: true }).fill("down+unreachable@example.com");
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByText("The sign-in service can't be reached. Check your connection and try again.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();

  const email = uniqueEmail("neon.change");
  await requestCode(page, email);
  await page.getByRole("button", { name: "Use a different email" }).click();
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
  await expect(page.getByLabel("Email", { exact: true })).toHaveValue(email);
});

test("Continue with Google leaves the page and comes back signed in to the page asked for", async ({ page }) => {
  await page.goto("/signin?next=%2Fsettings");
  // A marker on this document: a real redirect loads a new one, so the marker is gone after.
  await page.evaluate(() => {
    (window as unknown as { beforeGoogle?: boolean }).beforeGoogle = true;
  });
  await page.getByRole("button", { name: "Continue with Google" }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await expect(page.getByTestId("account-email")).toHaveText("casey.google@example.com");
  expect(await page.evaluate(() => (window as unknown as { beforeGoogle?: boolean }).beforeGoogle)).toBeUndefined();
});

test("signing out clears the session, so a reload stays signed out", async ({ page }) => {
  const email = uniqueEmail("neon.signout");
  await page.goto("/signin");
  await requestCode(page, email);
  await page.getByLabel("Code").fill(CODE);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toContainText(email);
  expect(await page.evaluate((key) => window.localStorage.getItem(key), SESSION_KEY)).not.toBeNull();

  await signOutFromSettings(page);
  await expect(page).toHaveURL(/\/signin$/);
  expect(await page.evaluate((key) => window.localStorage.getItem(key), SESSION_KEY)).toBeNull();
  await page.goto("/settings");
  await expect(page).toHaveURL(/\/signin\?next=%2Fsettings$/);
});

test("when Neon says yes but the API refuses the session, the sign-in page says so and stays put", async ({ page }) => {
  // +unverified gets a token for an unconfirmed address, which the real API refuses with a 401.
  const email = uniqueEmail("neon").replace("@", "+unverified@");
  await page.goto("/signin");
  await requestCode(page, email);
  await page.getByLabel("Code").fill(CODE);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(
    page.getByText(
      "You're signed in, but Parley's server didn't accept the session. Try again, and if it keeps happening, sign out and back in.",
    ),
  ).toBeVisible();
  await expect(page).toHaveURL(/\/signin$/);
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toHaveCount(0);
});

test("when the API answers sign-in with an error, the line under the form says so", async ({ page }) => {
  const email = uniqueEmail("neon.mefails");
  await page.goto("/signin");
  await requestCode(page, email);
  await page.route("**/api/me", (route) => route.fulfill({ status: 500, contentType: "application/json", body: "{}" }), {
    times: 1,
  });
  await page.getByLabel("Code").fill(CODE);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByText("Your account couldn't be opened. Try again.")).toBeVisible();
  await expect(page).toHaveURL(/\/signin$/);
});

test("a Google sign-in that can't start says so, stops spinning, and the next click goes through", async ({ page }) => {
  await page.goto("/signin?next=%2Fsettings");
  await page.evaluate((key) => window.localStorage.setItem(key, "1"), GOOGLE_FAILS_KEY);
  const google = page.getByRole("button", { name: "Continue with Google" });
  await google.click();
  await expect(page.getByText("Google sign-in couldn't start. Try again.")).toBeVisible();
  await expect(google).toBeEnabled();
  await expect(google).not.toHaveAttribute("aria-busy", "true");
  await expect(page).toHaveURL(/\/signin\?next=%2Fsettings$/);
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toHaveCount(0);

  await google.click();
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByTestId("account-email")).toHaveText("casey.google@example.com");
});

test("a new code that can't be sent shows Neon's reason and keeps the code step", async ({ page }) => {
  await page.clock.install();
  const email = uniqueEmail("neon").replace("@", "+resendfails@");
  await page.goto("/signin");
  await requestCode(page, email);
  await page.clock.fastForward(31_000);
  const resend = page.getByRole("button", { name: "Send a new code", exact: true });
  await expect(resend).toBeEnabled();
  await resend.click();
  await expect(page.getByText("Too many attempts. Wait a minute, then try again.")).toBeVisible();
  await expect(page.getByText(`A new code is on its way to ${email}.`)).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  // No new code went out, so no new cooldown, and the first code still signs in.
  await expect(resend).toBeEnabled();
  await page.getByLabel("Code").fill(CODE);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toContainText(email);
});

test("sign-up refuses a missing name before a code is sent", async ({ page }) => {
  await page.goto("/signup");
  await page.getByLabel("Work email").fill(uniqueEmail("neon.noname"));
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByText("Enter your name. It signs the emails Parley drafts for you.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Check your email" })).toHaveCount(0);
  await expect(page.getByLabel("Code")).toHaveCount(0);

  await page.getByLabel("Name").fill("   ");
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByText("Enter your name. It signs the emails Parley drafts for you.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Check your email" })).toHaveCount(0);
});

test("sign-in and sign-up link to each other", async ({ page }) => {
  await page.goto("/signin");
  await expect(page.getByText("New to Parley?")).toBeVisible();
  await page.getByRole("link", { name: "Create an account" }).click();
  await expect(page).toHaveURL(/\/signup$/);
  await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
  await expect(page.getByLabel("Name")).toBeVisible();

  await expect(page.getByText("Already have an account?")).toBeVisible();
  await page.getByRole("link", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/\/signin$/);
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
  await expect(page.getByLabel("Name")).toHaveCount(0);
});

test("sign-up and the code step stay light under a dark system theme", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.addInitScript(() => localStorage.setItem("parley.theme", "system"));
  await page.goto("/signup");
  const heading = page.getByRole("heading", { name: "Create your account" });
  await expect(heading).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator('div[data-theme="light"]').filter({ has: heading })).toHaveCount(1);

  await requestCode(page, uniqueEmail("neon.dark"), "Dana Night");
  const check = page.getByRole("heading", { name: "Check your email" });
  await expect(page.locator('div[data-theme="light"]').filter({ has: check })).toHaveCount(1);
  // The page itself paints light, whatever the system theme is.
  const background = await page
    .locator('div[data-theme="light"]')
    .filter({ has: check })
    .evaluate((el) => getComputedStyle(el).backgroundColor);
  expect(background).toBe("rgb(255, 255, 255)");
});

test("when the API can't check sign-in, the code step shows its reason and trying again works", async ({ page }) => {
  const email = uniqueEmail("neon.authdown");
  await page.goto("/signin");
  await requestCode(page, email);
  // Neon's key set out of reach can't be produced without calling Neon, so this is the API's
  // real 503 body for it (api/app/auth.py current_user), for one request.
  await page.route(
    "**/api/me",
    (route) =>
      route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({
          detail: { code: "auth_unavailable", message: "Sign-in is unavailable right now. Please try again shortly." },
        }),
      }),
    { times: 1 },
  );
  await page.getByLabel("Code").fill(CODE);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByText("Sign-in is unavailable right now. Try again in a minute.")).toBeVisible();
  await expect(page.getByText("Parley's server can't be reached", { exact: false })).toHaveCount(0);
  await expect(page).toHaveURL(/\/signin$/);

  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toContainText(email);
});
