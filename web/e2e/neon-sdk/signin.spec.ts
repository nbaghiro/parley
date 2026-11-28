import { expect, test as base, type Page } from "@playwright/test";

import { newAccount, todayHeading, uniqueEmail } from "../helpers";
import { CODE, EXPIRED_CODE, FakeNeonAuth, GOOGLE_ACCOUNT } from "./neonAuth";

/* The real Neon Auth adapter (src/lib/auth/neon.ts) and the real @neondatabase/neon-js SDK,
   served on :8035 with VITE_NEON_AUTH_URL pointed at the stand-in in ./neonAuth.ts. The e2e/neon/
   specs cover the sign-in screens over a fake client; these cover what that fake can't: the
   requests the SDK sends, the token it reads back and hands the API, its errors, the Google
   redirect, sign-out and the refresh before a token expires. The API is the real e2e API. */

const test = base.extend<{ neon: FakeNeonAuth }>({
  neon: async ({ page, request }, provide) => {
    const neon = new FakeNeonAuth(request);
    await neon.install(page);
    await provide(neon);
    expect(neon.unknown, "the SDK called a Neon endpoint the stand-in doesn't know").toEqual([]);
  },
});

/** The bearer tokens the app sends to the Parley API, in order. */
function bearerTokens(page: Page): string[] {
  const tokens: string[] = [];
  page.on("request", (request) => {
    if (!new URL(request.url()).pathname.startsWith("/api/")) return;
    const header = request.headers()["authorization"];
    if (header?.startsWith("Bearer ")) tokens.push(header.slice("Bearer ".length));
  });
  return tokens;
}

async function requestCode(page: Page, email: string, name?: string): Promise<void> {
  if (name !== undefined) await page.getByLabel("Name").fill(name);
  await page.getByLabel(name !== undefined ? "Work email" : "Email", { exact: true }).fill(email);
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
}

test("signing up sends Neon the code request and the name, and the API gets the JWT from set-auth-jwt", async ({ page, neon }) => {
  const sent = bearerTokens(page);
  const email = uniqueEmail("sdk.signup");
  await page.goto("/signup");
  await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
  // Signed out on arrival: the SDK asked for the session and got null.
  expect(neon.callsTo("GET", "/get-session").length).toBeGreaterThan(0);

  await requestCode(page, email, "Quinn Alvarez");
  expect(neon.callsTo("POST", "/email-otp/send-verification-otp").map((c) => c.body)).toEqual([{ email, type: "sign-in" }]);

  await page.getByLabel("Code").fill(CODE);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(todayHeading(page, "Quinn Alvarez")).toBeVisible();
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toContainText(email);

  const signIn = neon.callsTo("POST", "/sign-in/email-otp");
  expect(signIn.map((c) => c.body)).toEqual([{ email, otp: CODE, name: "Quinn Alvarez" }]);
  // The request went through the SDK, which labels every call it makes.
  expect(signIn[0]?.headers["x-neon-client-info"]).toBeTruthy();

  // Every API call carried the JWT Neon sent in the header, never the opaque session token.
  const jwt = neon.latestJwt();
  expect(sent.length).toBeGreaterThan(0);
  expect(new Set(sent)).toEqual(new Set([jwt]));
  expect(sent.some((token) => token.startsWith("opaque-session-"))).toBe(false);
});

test("signing in to an existing account sends no name and returns to the page asked for", async ({ page, request, neon }) => {
  const account = await newAccount(request, "active");
  await page.goto("/settings");
  await expect(page).toHaveURL(/\/signin\?next=%2Fsettings$/);
  await requestCode(page, account.email);
  await page.getByLabel("Code").fill(CODE);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByTestId("account-email")).toHaveText(account.email);
  expect(neon.callsTo("POST", "/sign-in/email-otp").map((c) => c.body)).toEqual([{ email: account.email, otp: CODE }]);
});

test("a wrong or expired code shows Better Auth's reason, not an outage, and the right code works", async ({ page, neon }) => {
  const email = uniqueEmail("sdk.wrong");
  await page.goto("/signin");
  await requestCode(page, email);

  await page.getByLabel("Code").fill("111111");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByText("That code isn't right. Check the email and try again, or send a new code.")).toBeVisible();
  await expect(page.getByText("The sign-in service can't be reached.", { exact: false })).toHaveCount(0);

  await page.getByLabel("Code").fill(EXPIRED_CODE);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByText("That code has expired. Send a new one.")).toBeVisible();

  await page.getByLabel("Code").fill(CODE);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toContainText(email);
  expect(neon.callsTo("POST", "/sign-in/email-otp")).toHaveLength(3);
});

test("Neon's rate limit and an outage each get their own line", async ({ page, neon }) => {
  await page.goto("/signin");
  await page.getByLabel("Email", { exact: true }).fill(uniqueEmail("sdk").replace("@", "+ratelimited@"));
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByText("Too many attempts. Wait a minute, then try again.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Check your email" })).toHaveCount(0);

  neon.down = true;
  await page.getByLabel("Email", { exact: true }).fill(uniqueEmail("sdk.down"));
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByText("The sign-in service can't be reached. Check your connection and try again.")).toBeVisible();
});

test("Continue with Google posts the callback URL, leaves the page and comes back signed in", async ({ page, neon }) => {
  await page.goto("/signin?next=%2Fsettings");
  await page.evaluate(() => {
    (window as unknown as { beforeGoogle?: boolean }).beforeGoogle = true;
  });
  await page.getByRole("button", { name: "Continue with Google" }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByTestId("account-email")).toHaveText(GOOGLE_ACCOUNT.email);
  // A full page load, and the SDK traded the verifier for the session and took it off the URL.
  expect(await page.evaluate(() => (window as unknown as { beforeGoogle?: boolean }).beforeGoogle)).toBeUndefined();
  expect(neon.callsTo("POST", "/sign-in/social").map((c) => c.body)).toEqual([
    { provider: "google", callbackURL: "http://localhost:8035/settings" },
  ]);
  expect(neon.callsTo("GET", "/get-session").some((c) => c.query.neon_auth_session_verifier === "verifier-1")).toBe(true);
  expect(page.url()).not.toContain("neon_auth_session_verifier");
});

test("signing out calls Neon's sign-out, so a reload stays signed out", async ({ page, neon }) => {
  const email = uniqueEmail("sdk.signout");
  await page.goto("/signin");
  await requestCode(page, email);
  await page.getByLabel("Code").fill(CODE);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toContainText(email);

  await page.getByRole("complementary", { name: "Sidebar" }).getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/signin$/);
  expect(neon.callsTo("POST", "/sign-out")).toHaveLength(1);
  await page.goto("/settings");
  await expect(page).toHaveURL(/\/signin\?next=%2Fsettings$/);
});

test("a token close to expiry is replaced through the SDK before the next API call", async ({ page, neon }) => {
  await page.clock.install();
  const sent = bearerTokens(page);
  const email = uniqueEmail("sdk.refresh");
  await page.goto("/signin");
  await requestCode(page, email);
  await page.getByLabel("Code").fill(CODE);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toContainText(email);
  const first = neon.latestJwt();
  const fetches = neon.callsTo("GET", "/get-session").length;

  // Neon tokens last 15 minutes. Five seconds short of that, both the SDK's session cache (which
  // ends ten seconds before expiry) and the keeper's margin say to fetch a new one.
  await page.clock.fastForward("14:55");
  // The app's own modules, from the dev server, so this is the same keeper the app uses.
  await page.evaluate(async (path) => {
    const endpoints = (await import(/* @vite-ignore */ path)) as { getMe: () => Promise<unknown> };
    await endpoints.getMe();
  }, "/src/lib/api/endpoints.ts");
  expect(neon.callsTo("GET", "/get-session").length).toBe(fetches + 1);
  const second = neon.latestJwt();
  expect(second).not.toBe(first);
  expect(sent.at(-1)).toBe(second);
});
