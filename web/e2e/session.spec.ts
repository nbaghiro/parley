import { expect, test } from "@playwright/test";

import {
    DEV_SESSION_KEY,
    apiAs,
    newAccount,
    ok,
    openAs,
    openDemoAccounts,
    stringIn,
} from "./helpers";
import { must } from "../src/test/must";

/* The session over time, on the real stack. Tokens live 15 minutes (the dev issuer matches Neon
   Auth), so these specs move the browser's clock forward with page.clock instead of waiting:
   the TokenKeeper must fetch a new token before the old one runs out, and a token the API stops
   accepting mid-session must send the recruiter to sign in and back. The API keeps real time,
   so the tokens it mints stay valid for it. */

/** Moves the browser's clock past the refresh margin of the token minted at sign-in. */
const PAST_REFRESH_MARGIN = "14:01";

test("a token near expiry is refreshed, and the next request carries the new one", async ({
    page,
    request,
}) => {
    await page.clock.install();
    const account = await newAccount(request, "new");
    await openAs(page, account, "/rules");
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();

    await page.clock.fastForward(PAST_REFRESH_MARGIN);
    await page.getByLabel("Send at most").fill("33");
    const put = page.waitForResponse(
        (r) => new URL(r.url()).pathname === "/api/settings" && r.request().method() === "PUT",
    );
    await page.getByRole("button", { name: "Save changes" }).first().click();
    const response = await put;

    expect(response.status()).toBe(200);
    const sent = response.request().headers().authorization;
    expect(sent).toMatch(/^Bearer \S+$/);
    expect(sent).not.toBe(`Bearer ${account.token}`);
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }),
    ).toBeVisible();

    // A new token is remembered for the next page load, and the API takes it. It may be newer than
    // the one the save carried: the API mints on real time while the browser's clock runs 14
    // minutes ahead, so every new token is already inside the refresh margin and the page's next
    // request (Ground rules reads today's sends and decisions again after a save) mints another.
    const session = await page.evaluate((key) => window.localStorage.getItem(key), DEV_SESSION_KEY);
    const stored = stringIn(JSON.parse(must(session, "the stored session")), "token");
    expect(stored).toBeTruthy();
    expect(stored).not.toBe(account.token);
    expect((await apiAs(request, { token: stored }).GET("/api/settings")).response.status).toBe(
        200,
    );
    // The save reached the database.
    expect((await ok(apiAs(request, account).GET("/api/settings"))).daily_limit).toBe(33);
});

test("a token the API stops accepting mid-session sends the recruiter to sign in, then back", async ({
    page,
    request,
}) => {
    await page.clock.install();
    const account = await newAccount(request, "new");
    await openAs(page, account, "/rules");
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();

    // The session the auth client holds goes bad without a reload: the next refresh picks up a
    // token the API refuses, the way a revoked Neon session would.
    await page.evaluate(
        ([key, value]) => {
            window.localStorage.setItem(key, value);
        },
        [
            DEV_SESSION_KEY,
            JSON.stringify({ email: account.email, name: account.name, token: "not-a-real-token" }),
        ] as const,
    );
    await page.clock.fastForward(PAST_REFRESH_MARGIN);
    await page.getByLabel("Send at most").fill("33");
    await page.getByRole("button", { name: "Save changes" }).first().click();

    await expect(page).toHaveURL(/\/signin\?next=%2Frules$/);
    await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();

    await openDemoAccounts(page);
    await page.getByLabel("Name").fill(account.name);
    await page.getByLabel("Work email").fill(account.email);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page).toHaveURL(/\/rules$/);
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
    // Nothing from the refused save was stored.
    await expect(page.getByLabel("Send at most")).toHaveValue("40");
});
