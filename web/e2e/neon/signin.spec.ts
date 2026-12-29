import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import {
    MARKETING_HEADING,
    sidebar,
    signOutFromSettings,
    todayHeading,
    uniqueEmail,
} from "../helpers";

/* The production sign-in screens (PasswordAuth, GoogleButton) and client (src/lib/auth/neon.ts),
   served on :8035, against the API's real /api/auth routes. scripts/e2e.sh runs the API with
   AUTH_STAND_IN=true, so Neon Auth's side is the API's in-memory stand-in (api/app/identity.py):
   every code is 000000, and Google is a page the API serves with Approve and Cancel. Everything
   from the form to the `parley_session` cookie and GET /api/me is real. */

const CODE = "000000";
const PASSWORD = "correct horse battery";
const ORIGIN = "http://localhost:8035";
const WRONG_PASSWORD = "That email and password don't match.";

/** An account made through the API's routes, confirmed unless `confirm` is false. */
async function account(
    request: APIRequestContext,
    prefix: string,
    options: { name?: string; confirm?: boolean } = {},
) {
    const email = uniqueEmail(prefix);
    const name = options.name ?? "Morgan Lee";
    // The sign-in routes check the Origin a browser sends; this is the page's own.
    const headers = { Origin: ORIGIN };
    const up = await request.post("/api/auth/sign-up", {
        data: { name, email, password: PASSWORD },
        headers,
    });
    expect(up.status(), await up.text()).toBe(200);
    expect(await up.json()).toMatchObject({ next: "code" });
    if (options.confirm !== false) {
        const verified = await request.post("/api/auth/verify", {
            data: { email, code: CODE },
            headers,
        });
        expect(verified.status(), await verified.text()).toBe(200);
    }
    return { email, name };
}

async function signInWithPassword(page: Page, email: string, password = PASSWORD): Promise<void> {
    await page.getByLabel("Email", { exact: true }).fill(email);
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

async function sessionCookie(page: Page) {
    return (await page.context().cookies()).find((c) => c.name === "parley_session");
}

test("a new recruiter signs up with a password and the emailed code, and lands on Today", async ({
    page,
}) => {
    const email = uniqueEmail("neon.signup");
    await page.goto("/signup");
    await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
    await expect(page.getByText("Local build")).toHaveCount(0);
    await page.getByLabel("Name").fill("Quinn Alvarez");
    await page.getByLabel("Work email").fill(email);
    await page.getByLabel("Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
    await expect(page.getByText(`We sent a 6-digit code to ${email}`)).toBeVisible();
    await page.getByLabel("Code").fill(CODE);
    await page.getByRole("button", { name: "Create account" }).click();
    await expect(todayHeading(page, "Quinn Alvarez")).toBeVisible();
    await expect(sidebar(page)).toContainText(email);
    await expect(page.getByText("Nothing needs you right now")).toBeVisible();

    // The session is a first-party HttpOnly cookie, and a reload keeps it.
    const cookie = await sessionCookie(page);
    expect(cookie?.httpOnly).toBe(true);
    expect(cookie?.sameSite).toBe("Lax");
    await page.reload();
    await expect(todayHeading(page, "Quinn Alvarez")).toBeVisible();
});

test("a recruiter signs in with their password and returns to the page they asked for", async ({
    page,
    request,
}) => {
    const { email } = await account(request, "neon.password");
    await page.goto("/settings");
    await expect(page).toHaveURL(/\/signin\?next=%2Fsettings$/);
    await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
    await signInWithPassword(page, email);
    await expect(page).toHaveURL(/\/settings$/);
    await expect(page.getByTestId("account-email")).toHaveText(email);
});

test("a wrong password and an unknown address get the same answer, and the right password still works", async ({
    page,
    request,
}) => {
    const { email, name } = await account(request, "neon.wrong");
    await page.goto("/signin");
    await signInWithPassword(page, email, "not the password");
    await expect(page.getByRole("alert")).toHaveText(WRONG_PASSWORD);
    await signInWithPassword(page, uniqueEmail("neon.nobody"), "not the password");
    await expect(page.getByRole("alert")).toHaveText(WRONG_PASSWORD);
    await expect(sidebar(page)).toHaveCount(0);

    await signInWithPassword(page, email);
    await expect(todayHeading(page, name)).toBeVisible();
});

test("a recruiter signs in with an emailed code instead, after a wrong one", async ({
    page,
    request,
}) => {
    const { email, name } = await account(request, "neon.code");
    await page.goto("/signin");
    await page.getByLabel("Email", { exact: true }).fill(email);
    await page.getByRole("button", { name: "Email me a code instead" }).click();
    await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
    await page.getByLabel("Code").fill("111111");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.getByRole("alert")).toHaveText(
        "That code isn't right. Check the email and try again, or send a new code.",
    );
    // A pasted code with a space in it still works.
    await page.getByLabel("Code").fill("000 000");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(todayHeading(page, name)).toBeVisible();
});

test("an address that never entered its code gets a new one when it signs in, and the code signs it in", async ({
    page,
    request,
}) => {
    const { email, name } = await account(request, "neon.unconfirmed", { confirm: false });
    await page.goto("/signin");
    await signInWithPassword(page, email);
    await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
    await expect(
        page.getByText("This address hasn't been confirmed yet.", { exact: false }),
    ).toBeVisible();
    await page.getByLabel("Code").fill(CODE);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(todayHeading(page, name)).toBeVisible();
});

test("signing up with an address that has an account goes to sign in, with the address kept", async ({
    page,
    request,
}) => {
    const { email } = await account(request, "neon.again");
    await page.goto("/signup");
    await page.getByLabel("Name").fill("Someone Else");
    await page.getByLabel("Work email").fill(email);
    await page.getByLabel("Password").fill("a different password");
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await expect(page).toHaveURL(/\/signin\?/);
    await expect(
        page.getByText("There's already an account for this address.", { exact: false }),
    ).toBeVisible();
    await expect(page.getByLabel("Email", { exact: true })).toHaveValue(email);
});

test("Forgot password sets a new one with a code and signs in, and the old password stops working", async ({
    page,
    request,
}) => {
    const { email, name } = await account(request, "neon.reset");
    await page.goto("/signin");
    await page.getByLabel("Email", { exact: true }).fill(email);
    await page.getByRole("link", { name: "Forgot password?" }).click();
    await expect(page.getByRole("heading", { name: "Reset your password" })).toBeVisible();
    await expect(page.getByLabel("Email", { exact: true })).toHaveValue(email);
    await page.getByRole("button", { name: "Email me a code" }).click();
    await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
    await page.getByLabel("Code").fill(CODE);
    await page.getByLabel("New password").fill("short");
    await page.getByRole("button", { name: "Set password and sign in" }).click();
    await expect(page.getByText("Use at least 8 characters.")).toBeVisible();
    await page.getByLabel("New password").fill("a brand new password");
    await page.getByRole("button", { name: "Set password and sign in" }).click();
    await expect(todayHeading(page, name)).toBeVisible();

    await signOutFromSettings(page);
    await expect(page).toHaveURL(/\/signin$/);
    await signInWithPassword(page, email);
    await expect(page.getByRole("alert")).toHaveText(WRONG_PASSWORD);
    await signInWithPassword(page, email, "a brand new password");
    await expect(todayHeading(page, name)).toBeVisible();
});

test("Continue with Google leaves the page and comes back signed in to the page asked for", async ({
    page,
}) => {
    const email = uniqueEmail("neon.google");
    await page.goto("/signin?next=%2Fsettings");
    await page.getByRole("button", { name: "Continue with Google" }).click();
    // The API's stand-in for Google's consent screen.
    await expect(page.getByRole("heading", { name: "Continue with Google" })).toBeVisible();
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Name").fill("Casey Brooks");
    await page.getByRole("button", { name: "Approve" }).click();
    await expect(page).toHaveURL(/^http:\/\/localhost:8035\/settings$/);
    await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
    await expect(page.getByTestId("account-email")).toHaveText(email);
});

test("cancelling Google comes back to sign in and says so", async ({ page }) => {
    await page.goto("/signin?next=%2Fsettings");
    await page.getByRole("button", { name: "Continue with Google" }).click();
    await expect(page.getByRole("heading", { name: "Continue with Google" })).toBeVisible();
    await page.getByRole("button", { name: "Cancel" }).click();
    await expect(page).toHaveURL(/\/signin\?error=google_cancelled$/);
    await expect(page.getByRole("alert")).toHaveText(
        "Google sign-in was cancelled. Try again, or sign in with your email.",
    );
    await expect(sidebar(page)).toHaveCount(0);
    expect(await sessionCookie(page)).toBeUndefined();
});

test("signing out ends the session, so a reload stays signed out", async ({ page, request }) => {
    const { email } = await account(request, "neon.signout");
    await page.goto("/signin");
    await signInWithPassword(page, email);
    await expect(sidebar(page)).toContainText(email);
    expect(await sessionCookie(page)).toBeDefined();

    await signOutFromSettings(page);
    await expect(page).toHaveURL(/\/signin$/);
    expect(await sessionCookie(page)).toBeUndefined();
    await page.goto("/settings");
    await expect(page).toHaveURL(/\/signin\?next=%2Fsettings$/);
});

test("deleting the account from Settings signs out, and the password no longer signs in", async ({
    page,
    request,
}) => {
    const { email } = await account(request, "neon.delete");
    await page.goto("/signin?next=%2Fsettings");
    await signInWithPassword(page, email);
    await expect(page.getByTestId("account-email")).toHaveText(email);

    await page.getByRole("button", { name: "Delete account" }).click();
    const confirm = page.getByRole("button", { name: "Delete my account" });
    await expect(confirm).toBeDisabled();
    await page.getByLabel(`Type ${email} to confirm`).fill(email);
    await confirm.click();
    await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();
    await expect(page).toHaveURL(/\/$/);
    expect(await sessionCookie(page)).toBeUndefined();

    await page.goto("/signin");
    await signInWithPassword(page, email);
    await expect(page.getByRole("alert")).toHaveText(WRONG_PASSWORD);
});

test("a rate limit on sending a code is explained, and the form stays put", async ({ page }) => {
    await page.goto("/signin");
    // The API's own 429 body for its per-address limit (api/app/routes/auth.py), for one request.
    await page.route(
        "**/api/auth/code",
        (route) =>
            route.fulfill({
                status: 429,
                contentType: "application/json",
                headers: { "Retry-After": "60" },
                body: JSON.stringify({
                    detail: {
                        code: "rate_limited",
                        message: "Too many attempts. Please wait a few minutes and try again.",
                    },
                }),
            }),
        { times: 1 },
    );
    await page.getByLabel("Email", { exact: true }).fill(uniqueEmail("neon.limited"));
    await page.getByRole("button", { name: "Email me a code instead" }).click();
    await expect(page.getByRole("alert")).toHaveText(
        "Too many attempts. Wait a few minutes, then try again.",
    );
    await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
});

test("when the API can't check sign-in, the form shows its reason and trying again goes on", async ({
    page,
    request,
}) => {
    const { email, name } = await account(request, "neon.authdown");
    await page.goto("/signin");
    // Neon's key set out of reach can't be produced through the stand-in, so this is the API's
    // real 503 body for it (api/app/auth.py current_user), for one request.
    await page.route(
        "**/api/me",
        (route) =>
            route.fulfill({
                status: 503,
                contentType: "application/json",
                body: JSON.stringify({
                    detail: {
                        code: "auth_unavailable",
                        message: "Sign-in is unavailable right now. Please try again shortly.",
                    },
                }),
            }),
        { times: 1 },
    );
    await signInWithPassword(page, email);
    await expect(page.getByRole("alert")).toHaveText(
        "Sign-in is unavailable right now. Try again in a minute.",
    );
    await expect(page).toHaveURL(/\/signin$/);

    // The session is already open, so trying again only loads the recruiter.
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(todayHeading(page, name)).toBeVisible();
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
    await page.addInitScript(() => {
        localStorage.setItem("parley.theme", "system");
    });
    await page.goto("/signup");
    const heading = page.getByRole("heading", { name: "Create your account" });
    await expect(heading).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await expect(page.locator('div[data-theme="light"]').filter({ has: heading })).toHaveCount(1);

    await page.getByLabel("Name").fill("Dana Night");
    await page.getByLabel("Work email").fill(uniqueEmail("neon.dark"));
    await page.getByLabel("Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    const check = page.getByRole("heading", { name: "Check your email" });
    await expect(page.locator('div[data-theme="light"]').filter({ has: check })).toHaveCount(1);
    // The page itself paints light, whatever the system theme is.
    const background = await page
        .locator('div[data-theme="light"]')
        .filter({ has: check })
        .evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(background).toBe("rgb(255, 255, 255)");
});
