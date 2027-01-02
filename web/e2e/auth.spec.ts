import type { Page } from "@playwright/test";

import {
    expect,
    test,
    apiAs,
    ok,
    demoAccounts,
    followSystemTheme,
    MARKETING_HEADING,
    newAccount,
    todayHeading,
    openAs,
    openDemoAccounts,
    searchesOf,
    signOutFromSettings,
    signUpWithCode,
    uniqueEmail,
    expectStatus,
} from "./helpers";

/** The status the search's top bar chip shows beside its name. */
const STATUS_LABEL: Record<string, string> = {
    draft: "Draft",
    running: "Running",
    paused: "Paused",
    closed: "Closed",
};

/* Every sign-in path the dev adapter offers, against the real API and its dev issuer: the
   "Sign in as" list, any other address, sign-up, the page a signed-out visitor asked for,
   staying signed in across a reload, signing out, and a token the API refuses. */

test("Option+Shift+D opens the demo accounts on sign-in and sign-up, even from the email field", async ({
    page,
    request,
}) => {
    const [account] = await demoAccounts(request);
    if (!account) throw new Error("no demo accounts");
    for (const [path, field] of [
        ["/signin", "Email"],
        ["/signup", "Work email"],
    ] as const) {
        await page.goto(path);
        await page.getByLabel(field, { exact: true }).click();
        await page.keyboard.press("Alt+Shift+KeyD");
        const dialog = page.getByRole("dialog", { name: "Demo accounts" });
        await expect(dialog).toBeVisible();
        await expect(dialog.getByText(account.name, { exact: false }).first()).toBeVisible();
        await page.keyboard.press("Escape");
        await expect(dialog).toBeHidden();
    }
});

test("each demo account signs in and lands on the right screen", async ({ page, request }) => {
    const accounts = await demoAccounts(request);
    expect(accounts.map((a) => a.key)).toEqual([
        "new",
        "drafting",
        "started",
        "active",
        "outreach",
        "replies",
        "wrapped",
    ]);

    for (const account of accounts) {
        // The account's searches as the API sees them, to know exactly which one it should open on.
        const searches = await searchesOf(request, account);
        await page.goto("/signin");
        await openDemoAccounts(page);
        await page.getByRole("button", { name: `Sign in as ${account.name}` }).click();
        if (account.lands === "search") {
            expect(searches, `${account.key} lands on its only search`).toHaveLength(1);
            const [only] = searches;
            if (!only) throw new Error("no search");
            await expect(page).toHaveURL(new RegExp(`/searches/${encodeURIComponent(only.id)}$`));
            await expect(page.getByRole("heading", { level: 1 })).toHaveText(only.title);
            await expectStatus(page, new RegExp(`^${STATUS_LABEL[only.status] ?? ""}`));
            await expect(
                page.getByRole("navigation", { name: "Searches" }).getByRole("link"),
            ).toHaveCount(1);
        } else {
            await expect(todayHeading(page, account.name)).toBeVisible();
            await expect(page).toHaveURL(/\/$/);
        }
        await expect(page.getByRole("complementary", { name: "Sidebar" })).toContainText(
            account.email,
        );
        await signOutFromSettings(page);
        await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
    }
});

test("the Sign in as list shows each account's stage", async ({ page, request }) => {
    const accounts = await demoAccounts(request);
    await page.goto("/signin");
    await openDemoAccounts(page);
    const list = page.getByRole("region", { name: "Sign in as" });
    for (const account of accounts) {
        await expect(
            list.getByRole("button", { name: `Sign in as ${account.name}` }),
        ).toContainText(account.stage);
    }
});

test("a new address signs up and lands on Today", async ({ page }) => {
    const email = uniqueEmail("signup");
    await page.goto("/signup");
    await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
    await signUpWithCode(page, { name: "Riley Park", email });
    await expect(todayHeading(page, "Riley Park")).toBeVisible();
    // A new recruiter has no searches yet.
    await expect(page.getByText("Nothing needs you right now")).toBeVisible();
    await page.getByRole("link", { name: "Settings" }).click();
    await expect(page.getByTestId("account-email")).toHaveText(email);
});

test("any other address signs in from the sign-in page, once the name and address are filled in", async ({
    page,
}) => {
    const email = uniqueEmail("other");
    await page.goto("/signin");
    await openDemoAccounts(page);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.getByText(/^Enter your name/)).toBeVisible();
    await page.getByLabel("Name").fill("Morgan Lee");
    await page.getByLabel("Work email").fill(email);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(todayHeading(page, "Morgan Lee")).toBeVisible();
});

test("the forms say what's missing before anything is sent", async ({ page }) => {
    await page.goto("/signup");
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await expect(
        page.getByText("Enter your name. It signs the emails Parley drafts for you."),
    ).toBeVisible();
    await expect(page.getByText("Enter your email address.")).toBeVisible();
    await expect(page.getByText("Choose a password.")).toBeVisible();
    await page.getByLabel("Name").fill("Riley Park");
    await page.getByLabel("Work email").fill("riley");
    await page.getByLabel("Password").fill("short");
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await expect(page.getByText("Use at least 8 characters.")).toBeVisible();
    await expect(
        page.getByText("Enter a valid email address, like avery@company.com."),
    ).toBeVisible();
    await expect(page).toHaveURL(/\/signup$/);
});

test("a signed-out visitor is sent to sign in and back to the page they asked for", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "new");
    await page.goto("/settings");
    await expect(page).toHaveURL(/\/signin\?next=%2Fsettings$/);
    await openDemoAccounts(page);
    await page.getByLabel("Name").fill(account.name);
    await page.getByLabel("Work email").fill(account.email);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page).toHaveURL(/\/settings$/);
    await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
});

function escapeRegExp(text: string): string {
    return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Signs in through the dev adapter's "any other address" form on the page already open. */
async function signInWithForm(page: Page, account: { name: string; email: string }) {
    await openDemoAccounts(page);
    await page.getByLabel("Name").fill(account.name);
    await page.getByLabel("Work email").fill(account.email);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

for (const target of ["/rules", "/needs", "/new", "search"] as const) {
    test(`a signed-out visit to ${target === "search" ? "a search" : target} returns there after sign-in`, async ({
        page,
        request,
    }) => {
        const account = await newAccount(request, "drafting");
        let path: string = target;
        let heading: string;
        if (target === "search") {
            const [search] = await searchesOf(request, account);
            if (!search) throw new Error("the drafting stage has a search");
            path = `/searches/${search.id}`;
            heading = search.title;
        } else {
            heading = { "/rules": "Ground rules", "/needs": "Needs you", "/new": "New search" }[
                target
            ];
        }
        await page.goto(path);
        await expect(page).toHaveURL(
            new RegExp(`/signin\\?next=${escapeRegExp(encodeURIComponent(path))}$`),
        );
        await signInWithForm(page, account);
        await expect(page).toHaveURL(new RegExp(`${escapeRegExp(path)}$`));
        await expect(page.getByRole("heading", { level: 1 })).toHaveText(heading);
    });
}

// A crafted ?next must never take the recruiter off the site, or back to a public page.
for (const next of ["//evil.com", "/\\evil.com", "/\t/evil.com", "/signup", "https://evil.com/"]) {
    test(`?next=${JSON.stringify(next)} lands on Today after sign-in`, async ({
        page,
        request,
        baseURL,
    }) => {
        const account = await newAccount(request, "new");
        await page.goto(`/signin?next=${encodeURIComponent(next)}`);
        await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
        await signInWithForm(page, account);
        await expect(todayHeading(page, account.name)).toBeVisible();
        expect(new URL(page.url()).origin).toBe(new URL(baseURL ?? "http://localhost:8030").origin);
        expect(new URL(page.url()).pathname).toBe("/");
    });
}

test("a session survives a reload, and signing out ends it", async ({ page, request }) => {
    const account = await newAccount(request, "new");
    await openAs(page, account);
    await expect(todayHeading(page, account.name)).toBeVisible();
    await page.reload();
    await expect(todayHeading(page, account.name)).toBeVisible();

    await signOutFromSettings(page);
    await expect(page).toHaveURL(/\/signin$/);
    await page.goto("/settings");
    await expect(page).toHaveURL(/\/signin\?next=%2Fsettings$/);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();
});

test("a signed-in recruiter who opens sign-in or sign-up goes to Today", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "new");
    await openAs(page, account, "/signin");
    await expect(todayHeading(page, account.name)).toBeVisible();
    await page.goto("/signup");
    await expect(todayHeading(page, account.name)).toBeVisible();
});

test("a token the API refuses counts as signed out", async ({ page }) => {
    await openAs(
        page,
        { email: "nobody@example.com", name: "Nobody", token: "not-a-real-token" },
        "/settings",
    );
    await expect(page).toHaveURL(/\/signin\?next=%2Fsettings$/);
    await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
});

test("a token for an unconfirmed address counts as signed out", async ({ page, request }) => {
    const email = uniqueEmail("unverified");
    const { token } = await ok(
        apiAs(request).POST("/api/dev/token", {
            body: { email, name: "Una Verified", verified: false },
        }),
    );
    await openAs(page, { email, name: "Una Verified", token }, "/");
    await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();
});

test("sign-in shows a loading state while the session is checked", async ({ page, request }) => {
    const account = await newAccount(request, "new");
    await openAs(page, account, "/signin");
    await expect(todayHeading(page, account.name)).toBeVisible();
    // Slow the real /api/me down so the splash is visible; the request still reaches the API.
    await page.route("**/api/me", async (route) => {
        await new Promise((resolve) => setTimeout(resolve, 800));
        await route.continue();
    });
    await page.reload();
    await expect(page.getByLabel("Loading")).toBeVisible();
    await expect(todayHeading(page, account.name)).toBeVisible();
});

test("the app says so when the API can't be reached, and recovers when it's back", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "new");
    await openAs(page, account, "/signin");
    await expect(todayHeading(page, account.name)).toBeVisible();
    // The one failure the real stack can't produce on demand: the API going away.
    const apiDown = (url: URL) => url.pathname.startsWith("/api/");
    await page.route(apiDown, (route) => route.abort("connectionrefused"));
    await page.reload();
    await expect(
        page.getByRole("heading", { name: "Parley can't reach its server" }),
    ).toBeVisible();
    await expect(
        page.getByText("The API isn't running. Start it with make api, then reload."),
    ).toBeVisible();

    // The API is back: Reload goes straight to Today on the real stack.
    await page.unroute(apiDown);
    await page.getByRole("button", { name: "Reload" }).click();
    await expect(todayHeading(page, account.name)).toBeVisible();
});

/** The bodies the real API answers with (api/app/errors.py, api/app/auth.py, routes/health.py). */
const DATABASE_UNAVAILABLE = {
    detail: {
        code: "database_unavailable",
        message: "Parley can't reach its database right now. Try again in a minute.",
    },
};
const AUTH_UNAVAILABLE = {
    detail: {
        code: "auth_unavailable",
        message: "Sign-in is unavailable right now. Please try again shortly.",
    },
};
const HEALTH_DATABASE_DOWN = { status: "degraded", database: "unreachable" };

test("the offline page names a database that's down, and says when the API answers again", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "new");
    await openAs(page, account, "/signin");
    await expect(todayHeading(page, account.name)).toBeVisible();

    // What the real API answers while Postgres is down (api/tests/integration/test_health.py
    // checks both against a closed port): /api/me a 503 database_unavailable, /api/health a 503.
    const me = "**/api/me";
    const health = "**/api/health";
    await page.route(me, (route) =>
        route.fulfill({
            status: 503,
            contentType: "application/json",
            body: JSON.stringify(DATABASE_UNAVAILABLE),
        }),
    );
    await page.route(health, (route) =>
        route.fulfill({
            status: 503,
            contentType: "application/json",
            body: JSON.stringify(HEALTH_DATABASE_DOWN),
        }),
    );
    await page.goto("/settings");
    await expect(
        page.getByRole("heading", { name: "Parley can't reach its server" }),
    ).toBeVisible();
    await expect(
        page.getByText("The API can't reach Postgres. Start it with make up, then reload."),
    ).toBeVisible();
    // Still signed in: the recruiter isn't sent to sign in for the server's trouble.
    await expect(page).toHaveURL(/\/settings$/);
    await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toHaveCount(0);

    // An error the API answers with, rather than a missing database.
    await page.unroute(health);
    await page.route(health, (route) =>
        route.fulfill({ status: 500, contentType: "application/json", body: "{}" }),
    );
    await page.reload();
    await expect(
        page.getByText("The API answered with an error. Check its log, then reload."),
    ).toBeVisible();

    // The real health check answers while /api/me still fails.
    await page.unroute(health);
    await page.reload();
    await expect(page.getByText("The API is answering again. Reload to continue.")).toBeVisible();

    await page.unroute(me);
    await page.getByRole("button", { name: "Reload" }).click();
    await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
});

test("the offline and sign-in unavailable pages follow a dark system theme", async ({
    page,
    request,
}) => {
    await page.emulateMedia({ colorScheme: "dark" });
    await followSystemTheme(page);
    const account = await newAccount(request, "new");
    await openAs(page, account, "/signin");
    await expect(todayHeading(page, account.name)).toBeVisible();
    const dark = async (heading: string) => {
        const title = page.getByRole("heading", { name: heading });
        await expect(title).toBeVisible();
        await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
        const colors = await title.evaluate((el) => {
            const bg = el.closest(".bg-bg");
            if (!bg) throw new Error("no .bg-bg ancestor");
            return { text: getComputedStyle(el).color, page: getComputedStyle(bg).backgroundColor };
        });
        expect(colors).toEqual({ text: "rgb(236, 236, 238)", page: "rgb(15, 16, 18)" });
    };

    // The API going away, the one failure the real stack can't produce on demand.
    const apiDown = (url: URL) => url.pathname.startsWith("/api/");
    await page.route(apiDown, (route) => route.abort("connectionrefused"));
    await page.reload();
    await dark("Parley can't reach its server");
    await page.unroute(apiDown);

    // Neon's key set out of reach: the API's real 503 body for it.
    await page.route("**/api/me", (route) =>
        route.fulfill({
            status: 503,
            contentType: "application/json",
            body: JSON.stringify(AUTH_UNAVAILABLE),
        }),
    );
    await page.reload();
    await dark("Sign-in is unavailable right now");
});

test("an unexpected 500 from the API shows the offline page, not sign in", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "new");
    await openAs(page, account, "/signin");
    await expect(todayHeading(page, account.name)).toBeVisible();
    await page.route("**/api/me", (route) =>
        route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" }),
    );
    await page.goto("/needs");
    await expect(
        page.getByRole("heading", { name: "Parley can't reach its server" }),
    ).toBeVisible();
    await expect(page).toHaveURL(/\/needs$/);
    await page.unroute("**/api/me");
    await page.getByRole("button", { name: "Reload" }).click();
    await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();
});

test("when the API can't check sign-in, the page says so and Try again goes on", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "new");
    await openAs(page, account, "/signin");
    await expect(todayHeading(page, account.name)).toBeVisible();
    // Neon's key set out of reach can't be produced without calling Neon, so this one answer is
    // the API's real 503 body for it. Everything else is the real stack.
    let healthCalls = 0;
    page.on("request", (r) => {
        if (new URL(r.url()).pathname === "/api/health") healthCalls += 1;
    });
    await page.route("**/api/me", (route) =>
        route.fulfill({
            status: 503,
            contentType: "application/json",
            body: JSON.stringify(AUTH_UNAVAILABLE),
        }),
    );
    await page.goto("/settings");
    await expect(
        page.getByRole("heading", { name: "Sign-in is unavailable right now" }),
    ).toBeVisible();
    await expect(
        page.getByText("Parley can't check your sign-in at the moment. Try again in a minute."),
    ).toBeVisible();
    await expect(page.getByRole("heading", { name: "Parley can't reach its server" })).toHaveCount(
        0,
    );
    await expect(page.getByText(/make api|make up/)).toHaveCount(0);
    await expect(page).toHaveURL(/\/settings$/);
    expect(healthCalls).toBe(0);

    // Still unavailable: Try again stays on the page.
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(
        page.getByRole("heading", { name: "Sign-in is unavailable right now" }),
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "Try again" })).toBeEnabled();

    await page.unroute("**/api/me");
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
    await expect(page.getByTestId("account-email")).toHaveText(account.email);
});

test("a dev token that can't be minted is explained, and trying again signs in", async ({
    page,
    request,
}) => {
    const accounts = await demoAccounts(request);
    const account = accounts.find((a) => a.lands === "today");
    if (!account) throw new Error("no demo account lands on Today");
    await page.goto("/signin");
    // Only the first POST /api/dev/token fails; the next one reaches the real dev issuer.
    await page.route("**/api/dev/token", (route) => route.abort("connectionrefused"), { times: 1 });
    await openDemoAccounts(page);
    await page.getByRole("button", { name: `Sign in as ${account.name}` }).click();
    await expect(
        page.getByText("Parley's server can't be reached. Start the API, then try again."),
    ).toBeVisible();
    await expect(page).toHaveURL(/\/signin$/);

    await page.getByRole("button", { name: `Sign in as ${account.name}` }).click();
    await expect(todayHeading(page, account.name)).toBeVisible();
});

test("a session the API won't open is explained on the sign-in page", async ({ page }) => {
    const email = uniqueEmail("me.fails");
    await page.goto("/signin");
    // The dev issuer signs the address in, then /api/me answers with an error once.
    await page.route(
        "**/api/me",
        (route) => route.fulfill({ status: 500, contentType: "application/json", body: "{}" }),
        {
            times: 1,
        },
    );
    await openDemoAccounts(page);
    await page.getByLabel("Name").fill("Drew Fail");
    await page.getByLabel("Work email").fill(email);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.getByText("Your account couldn't be opened. Try again.")).toBeVisible();
    await expect(page).toHaveURL(/\/signin$/);

    // The auth client still holds the session, so trying again reaches the real /api/me.
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(todayHeading(page, "Drew Fail")).toBeVisible();
});

test("a session the API refuses outright says so on the sign-in page", async ({ page }) => {
    // The dev adapter mints an unconfirmed address's token for a +unverified address, and the
    // real API refuses it with a 401 email_not_verified.
    const email = uniqueEmail("me.refused").replace("@", "+unverified@");
    await page.goto("/signin");
    const refused = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/me");
    await openDemoAccounts(page);
    await page.getByLabel("Name").fill("Rae Fused");
    await page.getByLabel("Work email").fill(email);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    expect((await refused).status()).toBe(401);
    await expect(
        page.getByText(
            "You're signed in, but Parley's server didn't accept the session. Try again, and if it keeps happening, sign out and back in.",
        ),
    ).toBeVisible();
    await expect(page).toHaveURL(/\/signin$/);
    await page.keyboard.press("Escape");
    await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
    await expect(page.getByRole("complementary", { name: "Sidebar" })).toHaveCount(0);

    // Going anywhere private still asks for sign-in.
    await page.goto("/settings");
    await expect(page).toHaveURL(/\/signin\?next=%2Fsettings$/);
    await expect(page.getByRole("complementary", { name: "Sidebar" })).toHaveCount(0);
});
