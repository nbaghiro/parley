import type { APIRequestContext, Route } from "@playwright/test";

import {
    expect,
    test,
    apiAs,
    ok,
    connectGmail,
    consentWith,
    eventually,
    newAccount,
    openAs,
    sidebar,
    signedInAt,
    withCode,
    type Schemas,
} from "./helpers";

/* Gmail on the real stack (plan 9, M4). Connecting starts with GET /api/connections/gmail/start,
   which answers with the consent URL. The e2e API runs with fake providers and no Google client,
   so its consent URL goes straight to the web app's /connect/gmail with a fake code, the way
   Google would after the recruiter allows access. That page posts the code and state to
   POST /api/connections/gmail/callback with the recruiter's sign-in; the API checks the state was
   started by the same recruiter, seals the fake token and answers where to go, which is the page
   the connection started from with ?gmail=connected. Disconnecting removes the connection.
   Nothing here reaches Google. */

const CALLBACK = "/api/connections/gmail/callback";

function isCallback(r: { url(): string; request(): { method(): string } }): boolean {
    return r.url().endsWith(CALLBACK) && r.request().method() === "POST";
}

async function gmailOf(
    request: APIRequestContext,
    account: { token: string },
): Promise<Schemas["ConnectionOut"] | undefined> {
    return (await ok(apiAs(request, account).GET("/api/connections"))).find(
        (c) => c.provider === "gmail",
    );
}

/** The consent URL GET /api/connections/gmail/start answers for the account, from Settings. */
async function consentLink(request: APIRequestContext, account: { token: string }): Promise<URL> {
    const { url } = await ok(
        apiAs(request, account).GET("/api/connections/gmail/start", {
            params: { query: { return_to: "/settings" } },
        }),
    );
    return new URL(url);
}

test("a new recruiter connects Gmail and comes back to Settings with it connected", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new", "/settings");
    const gmail = page.getByRole("region", { name: "Gmail" });
    await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
    expect(await gmailOf(request, account)).toBeUndefined();

    const start = page.waitForResponse((r) => r.url().includes("/api/connections/gmail/start"));
    await gmail.getByRole("button", { name: "Connect Gmail" }).click();
    const started = await start;
    expect(started.status()).toBe(200);
    expect(new URL(started.url()).searchParams.get("return_to")).toBe("/settings");

    // The list of connections is held on the way back, so the card has only what the session
    // read before the callback landed: it waits rather than offer Connect Gmail again.
    let release!: () => void;
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route("**/api/connections", async (route) => {
        await held;
        await route.continue();
    });

    // Back from the consent screen: the outcome is shown once and dropped from the URL.
    await expect(page).toHaveURL(/\/settings$/, { timeout: 15_000 });
    const back = page.getByRole("region", { name: "Gmail" });
    await expect(back.getByTestId("gmail-status")).toHaveText("Checking Gmail…");
    await expect(back.getByRole("button", { name: "Connect Gmail" })).toHaveCount(0);
    await expect(back.getByRole("button", { name: "Disconnect" })).toHaveCount(0);
    release();
    await page.unroute("**/api/connections");
    await expect(back.getByRole("status")).toHaveText(
        "Gmail is connected. Approved emails send from it, and Parley reads replies to them.",
    );
    await expect(back.getByTestId("gmail-status")).toHaveText(/^Connected/);
    expect((await gmailOf(request, account))?.status).toBe("ok");

    await page.reload();
    await expect(
        page.getByRole("region", { name: "Gmail" }).getByTestId("gmail-status"),
    ).toHaveText(/^Connected/);
    await expect(page.getByRole("region", { name: "Gmail" }).getByRole("status")).toHaveCount(0);
});

test("a connected Gmail shows its address and disconnects after asking", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "active", "/settings");
    const gmail = page.getByRole("region", { name: "Gmail" });
    // The active demo account's Gmail is its own address.
    await expect(gmail.getByTestId("gmail-status")).toHaveText(`Connected as ${account.email}`);

    await gmail.getByRole("button", { name: "Disconnect" }).click();
    await expect(gmail).toContainText(
        "Disconnect Gmail? Nothing sends and replies aren't read until you connect it again.",
    );
    await gmail.getByRole("button", { name: "Keep it" }).click();
    expect((await gmailOf(request, account))?.status).toBe("ok");

    await gmail.getByRole("button", { name: "Disconnect" }).click();
    const removed = page.waitForResponse(
        (r) => r.url().endsWith("/api/connections/gmail") && r.request().method() === "DELETE",
    );
    await gmail.getByRole("button", { name: "Disconnect" }).last().click();
    expect((await removed).status()).toBe(204);
    await expect(gmail.getByRole("status")).toHaveText(
        "Gmail is disconnected. Approved emails wait until you connect it again.",
    );
    await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
    await expect(gmail.getByRole("button", { name: "Connect Gmail" })).toBeVisible();
    expect(await gmailOf(request, account)).toBeUndefined();
});

test("Disconnect asks with focus on Keep it, and Escape closes it with focus back on Disconnect", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "active", "/settings");
    const gmail = page.getByRole("region", { name: "Gmail" });
    const disconnect = gmail.getByRole("button", { name: "Disconnect", exact: true });
    const confirm = gmail.getByRole("group", { name: "Disconnect Gmail" });

    await disconnect.focus();
    await page.keyboard.press("Enter");
    await expect(confirm.getByRole("button", { name: "Keep it" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(confirm).toHaveCount(0);
    await expect(disconnect).toBeFocused();

    await page.keyboard.press("Enter");
    await page.keyboard.press("Enter");
    await expect(confirm).toHaveCount(0);
    await expect(disconnect).toBeFocused();
    expect((await gmailOf(request, account))?.status).toBe("ok");

    // Disconnecting from the keyboard leaves focus on Connect Gmail, where the card goes on.
    await page.keyboard.press("Enter");
    await page.keyboard.press("Tab");
    await expect(confirm.getByRole("button", { name: "Disconnect" })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(gmail.getByRole("button", { name: "Connect Gmail" })).toBeFocused();
    expect(await gmailOf(request, account)).toBeUndefined();
});

test("the start failing says so and leaves Gmail as it was", async ({ page, request }) => {
    await signedInAt(page, request, "new", "/settings");
    await page.route("**/api/connections/gmail/start**", (route) =>
        route.abort("connectionrefused"),
    );
    const gmail = page.getByRole("region", { name: "Gmail" });
    await gmail.getByRole("button", { name: "Connect Gmail" }).click();
    await expect(gmail.getByRole("alert")).toHaveText(
        "Parley's server can't be reached. Check your connection and try again.",
    );
    await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
    await expect(gmail.getByRole("button", { name: "Connect Gmail" })).toBeEnabled();
});

for (const { name, change, landing, text } of [
    {
        name: "a code Google refuses",
        change: withCode("fake-gmail-bad"),
        landing: "/settings?gmail=failed",
        text: "Gmail couldn't be connected. Try again in a minute.",
    },
    {
        name: "a grant with a permission left unticked",
        change: withCode("fake-gmail-noscope"),
        landing: "/settings?gmail=denied&reason=scope",
        text: "Gmail wasn't connected because a permission was left unticked. Try again and allow both permissions.",
    },
    {
        name: "a refused consent",
        // What Google sends back when the recruiter clicks Cancel: an error and no code.
        change: (url: URL) => {
            url.searchParams.delete("code");
            url.searchParams.set("error", "access_denied");
        },
        landing: "/settings?gmail=denied&reason=access_denied",
        text: "Gmail wasn't connected because access wasn't granted. Try again and allow both permissions.",
    },
    {
        name: "a tampered link",
        change: (url: URL) => {
            url.searchParams.set("state", "not-a-signed-state");
        },
        landing: "/settings?gmail=failed&reason=state",
        text: "Gmail couldn't be connected. Try again in a minute.",
    },
]) {
    test(`coming back from ${name} says so and connects nothing`, async ({ page, request }) => {
        const account = await signedInAt(page, request, "new", "/settings");
        await consentWith(page, change);
        const back = page.waitForResponse(isCallback);
        await page
            .getByRole("region", { name: "Gmail" })
            .getByRole("button", { name: "Connect Gmail" })
            .click();
        const callback = await back;
        expect(callback.status()).toBe(200);
        expect(await callback.json()).toMatchObject({ location: landing });
        const gmail = page.getByRole("region", { name: "Gmail" });
        await expect(gmail.getByRole("alert")).toHaveText(text, { timeout: 15_000 });
        await expect(page).toHaveURL(/\/settings$/);
        await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
        expect(await gmailOf(request, account)).toBeUndefined();
    });
}

test("coming back on a link that expired says so and connects nothing", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new", "/settings");
    // A state the API signed for this recruiter whose ten minutes are up (a dev issuer route).
    const { state } = await ok(apiAs(request, account).GET("/api/dev/gmail/expired-state"));
    await consentWith(page, (url) => {
        url.searchParams.set("state", state);
    });
    const back = page.waitForResponse(isCallback);
    await page
        .getByRole("region", { name: "Gmail" })
        .getByRole("button", { name: "Connect Gmail" })
        .click();
    expect(await (await back).json()).toMatchObject({
        location: "/settings?gmail=failed&reason=expired",
    });
    const gmail = page.getByRole("region", { name: "Gmail" });
    await expect(gmail.getByRole("alert")).toHaveText(
        "Gmail wasn't connected because the link from Google expired. Connect it again.",
        { timeout: 15_000 },
    );
    await expect(page).toHaveURL(/\/settings$/);
    expect(await gmailOf(request, account)).toBeUndefined();
});

test("a consent link started from someone else's account never connects to it", async ({
    page,
    request,
}) => {
    // Someone starts a connection on their own account and sends the consent link to a recruiter,
    // who approves it in their own signed-in browser.
    const other = await newAccount(request, "new");
    const link = await consentLink(request, other);

    const account = await signedInAt(page, request, "new", "/settings");
    // The page says it's connecting while the API decides (held here until that's been seen).
    let release!: () => void;
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route(`**${CALLBACK}`, async (route) => {
        await held;
        await route.continue();
    });
    const back = page.waitForResponse(isCallback);
    await page.goto(link.pathname + link.search);
    await expect(page.getByRole("status").filter({ hasText: "Connecting Gmail" })).toBeVisible();
    release();
    expect(await (await back).json()).toMatchObject({ outcome: "failed", reason: "account" });
    const gmail = page.getByRole("region", { name: "Gmail" });
    await expect(gmail.getByRole("alert")).toHaveText(
        "Gmail wasn't connected because that link was started from a different Parley account. Connect it from your own Settings.",
        { timeout: 15_000 },
    );
    expect(await gmailOf(request, account)).toBeUndefined();
    expect(await gmailOf(request, other)).toBeUndefined();
});

test("coming back to the consent page signed out asks to sign in, then connects", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "new");
    const link = await consentLink(request, account);
    await page.goto(link.pathname + link.search);
    await expect(page).toHaveURL(/\/signin\?next=/);
    // Once signed in, the consent page finishes the connection.
    await openAs(page, account, link.pathname + link.search);
    await expect(page.getByRole("region", { name: "Gmail" }).getByRole("status")).toHaveText(
        /^Gmail is connected\./,
        { timeout: 15_000 },
    );
    expect((await gmailOf(request, account))?.status).toBe("ok");
});

test("a failed disconnect says so and leaves Gmail connected", async ({ page, request }) => {
    const account = await signedInAt(page, request, "active", "/settings");
    const gmail = page.getByRole("region", { name: "Gmail" });
    await expect(gmail.getByTestId("gmail-status")).toHaveText(`Connected as ${account.email}`);
    await page.route("**/api/connections/gmail", (route) =>
        route.request().method() === "DELETE"
            ? route.fulfill({ status: 500, json: {} })
            : route.continue(),
    );
    await gmail.getByRole("button", { name: "Disconnect" }).click();
    await gmail.getByRole("button", { name: "Disconnect" }).last().click();
    await expect(gmail.getByRole("alert")).toHaveText("Gmail couldn't be disconnected. Try again.");
    await expect(gmail.getByTestId("gmail-status")).toHaveText(`Connected as ${account.email}`);
    expect((await gmailOf(request, account))?.status).toBe("ok");

    await page.unroute("**/api/connections/gmail");
    await gmail.getByRole("button", { name: "Disconnect" }).last().click();
    await expect(gmail.getByRole("status")).toHaveText(
        "Gmail is disconnected. Approved emails wait until you connect it again.",
    );
    await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
    expect(await gmailOf(request, account)).toBeUndefined();
});

test("the Gmail card shows it's loading until the connections arrive", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "active");
    let release!: () => void;
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route("**/api/connections", async (route) => {
        await held;
        await route.continue();
    });
    await openAs(page, account, "/settings");
    const gmail = page.getByRole("region", { name: "Gmail" });
    await expect(gmail).toHaveAttribute("aria-busy", "true");
    // Until then the line says what the session knows: connected, without the address yet.
    await expect(gmail.getByTestId("gmail-status")).toHaveText("Connected");
    release();
    await expect(gmail).not.toHaveAttribute("aria-busy", "true");
    await expect(gmail.getByTestId("gmail-status")).toHaveText(`Connected as ${account.email}`);
});

test("a failed load says so on the Gmail card, and Try again loads it", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "active");
    await page.route("**/api/connections", (route) => route.abort("connectionrefused"));
    await openAs(page, account, "/settings");
    const gmail = page.getByRole("region", { name: "Gmail" });
    await expect(gmail.getByRole("alert")).toHaveText(
        "Parley's server can't be reached. Check your connection and try again.",
    );
    await expect(gmail).not.toHaveAttribute("aria-busy", "true");
    await page.unroute("**/api/connections");
    await gmail.getByRole("button", { name: "Try again" }).click();
    await expect(gmail.getByTestId("gmail-status")).toHaveText(`Connected as ${account.email}`);
    await expect(gmail.getByRole("alert")).toHaveCount(0);
});

test("coming back on a consent link that was already used says so and leaves Gmail as it was", async ({
    page,
    request,
}) => {
    // A recruiter connects, then presses Back onto /connect/gmail: the same state and code again.
    const account = await signedInAt(page, request, "new", "/settings");
    const link = await consentLink(request, account);
    expect(link.pathname).toBe("/connect/gmail");
    expect(link.searchParams.get("state")).toBeTruthy();
    expect(link.searchParams.get("code")).toBeTruthy();

    await page.goto(link.pathname + link.search);
    const gmail = page.getByRole("region", { name: "Gmail" });
    await expect(gmail.getByRole("status")).toHaveText(/^Gmail is connected\./, {
        timeout: 15_000,
    });
    // The mailbox workflow stamps checked_at as it reads, so that's left out of the comparison.
    const rows = async () =>
        (await ok(apiAs(request, account).GET("/api/connections"))).map(
            ({ checked_at: _, ...rest }) => rest,
        );
    const before = await rows();
    expect((await gmailOf(request, account))?.status).toBe("ok");

    const back = page.waitForResponse(isCallback);
    await page.goto(link.pathname + link.search);
    expect(await (await back).json()).toMatchObject({
        outcome: "failed",
        reason: "used",
        location: "/settings?gmail=failed&reason=used",
    });
    await expect(gmail.getByRole("alert")).toHaveText(
        "Gmail wasn't connected because that link from Google was already used. Connect it again.",
        { timeout: 15_000 },
    );
    await expect(page).toHaveURL(/\/settings$/);
    // The connection made the first time is untouched.
    await expect(gmail.getByTestId("gmail-status")).toHaveText(`Connected as ${account.email}`);
    expect(await rows()).toEqual(before);
});

for (const { name, fail } of [
    { name: "can't reach the server", fail: (route: Route) => route.abort("connectionrefused") },
    {
        name: "answers with a server error",
        fail: (route: Route) =>
            route.fulfill({ status: 503, json: { detail: { message: "down" } } }),
    },
]) {
    test(`a callback that ${name} lands on Settings saying so and connects nothing`, async ({
        page,
        request,
    }) => {
        const account = await signedInAt(page, request, "new", "/settings");
        let called = 0;
        await page.route(`**${CALLBACK}`, async (route) => {
            if (route.request().method() !== "POST") return route.continue();
            called += 1;
            return fail(route);
        });
        await page
            .getByRole("region", { name: "Gmail" })
            .getByRole("button", { name: "Connect Gmail" })
            .click();
        const gmail = page.getByRole("region", { name: "Gmail" });
        await expect(gmail.getByRole("alert")).toHaveText(
            "Gmail couldn't be connected. Try again in a minute.",
            { timeout: 15_000 },
        );
        await expect(page).toHaveURL(/\/settings$/);
        expect(called).toBeGreaterThan(0);
        await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
        await expect(gmail.getByRole("button", { name: "Connect Gmail" })).toBeEnabled();
        expect(await gmailOf(request, account)).toBeUndefined();
    });
}

test("reconnecting from Needs you comes back there with a note that Gmail is connected, and Dismiss clears it", async ({
    page,
    request,
}) => {
    test.slow();
    const account = await newAccount(request, "drafting");
    // The fake Gmail connects this grant, then refuses to read the mailbox with it, as Google does
    // with a revoked grant, so the connection shows as failed.
    await connectGmail(request, account, "fake-gmail-revoked");
    await eventually(
        async () => gmailOf(request, account),
        (gmail) => gmail?.status === "failed",
        30_000,
        "Gmail marked failed",
    );

    await openAs(page, account);
    await sidebar(page)
        .getByRole("link", { name: /^Needs you/ })
        .click();
    await page
        .getByRole("tablist", { name: "Kinds" })
        .getByRole("tab", { name: /^Connections/ })
        .click();
    await page
        .getByRole("region", { name: "Gmail connection" })
        .getByRole("button", { name: "Reconnect Gmail" })
        .click();

    const note = page.getByRole("status").filter({ hasText: /^Gmail is connected\./ });
    await expect(note).toHaveText(
        "Gmail is connected. Approved emails send from it, and Parley reads replies to them.",
        { timeout: 15_000 },
    );
    await expect(page).toHaveURL(/\/needs/);
    await expect(page).not.toHaveURL(/gmail=/);
    expect((await gmailOf(request, account))?.status).toBe("ok");
    await note.locator("xpath=..").getByRole("button", { name: "Dismiss" }).click();
    await expect(note).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();
});
