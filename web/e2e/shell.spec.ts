import { expect, test, type Page } from "@playwright/test";

import {
    apiAs,
    ok,
    followSystemTheme,
    MARKETING_HEADING,
    newAccount,
    openAs,
    searchesOf,
    signedInAt,
    todayHeading,
} from "./helpers";
import { must } from "../src/test/must";

/* The signed-in shell on the real stack: Today, the sidebar and its counts, keyboard shortcuts,
   the screens that arrive in later milestones, not found, the search list failing or still
   loading, the phone drawer, and both themes. */

/** Moves focus off any field, so a key press reaches the page's own shortcuts. */
async function blurFocus(page: Page): Promise<void> {
    await page.evaluate(() => {
        if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    });
}

test("Today greets a new recruiter with nothing waiting", async ({ page, request }) => {
    const account = await signedInAt(page, request, "new");
    await expect(todayHeading(page, account.name)).toBeVisible();
    const needs = page.getByRole("region", { name: "Needs you" });
    await expect(needs.getByText("Nothing waiting", { exact: true })).toBeVisible();
    await expect(needs.getByText(/^Nothing needs you right now\./)).toBeVisible();
    await expect(
        page.getByText("You approve each person and their intro. Follow-ups send on schedule"),
    ).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Searches" })).toHaveText(
        "No searches yet. Start one with New search.",
    );
});

test("Today and the sidebar show an active recruiter's searches and what needs them", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "active");
    await expect(todayHeading(page, account.name)).toBeVisible();

    // The account's searches as the API sees them: the sidebar's counts must be these.
    const all = await searchesOf(request, account);
    const { total } = await ok(apiAs(request, account).GET("/api/needs/count"));
    expect(total, "the active demo stage has things waiting").toBeGreaterThan(1);

    const sidebar = page.getByRole("complementary", { name: "Sidebar" });
    const searches = sidebar.getByRole("navigation", { name: "Searches" });
    await expect(searches.getByRole("link")).toHaveCount(all.length);
    for (const s of all) {
        await expect(searches.getByRole("link", { name: s.title })).toBeVisible();
    }

    // The sidebar badge and Today's needs card carry the same total.
    await expect(sidebar.getByRole("link", { name: /Needs you/ })).toHaveText(
        new RegExp(`Needs you\\s*${String(total)}$`),
    );
    const waiting = page.getByRole("region", { name: "Needs you" });
    await expect(waiting.getByText(`${String(total)} items`, { exact: true })).toBeVisible();
    await expect(waiting).toHaveAttribute("data-need", "true");
});

test("N opens New search from anywhere except a text field", async ({ page, request }) => {
    const account = await signedInAt(page, request, "new");
    await expect(todayHeading(page, account.name)).toBeVisible();
    await page.getByLabel("Message Parley").press("n");
    await expect(page).toHaveURL(/\/$/);
    await page.getByLabel("Message Parley").blur();
    await page.keyboard.press("n");
    await expect(page).toHaveURL(/\/new$/);
    await expect(page.getByRole("heading", { name: "New search", level: 1 })).toBeVisible();
});

test("N with a modifier leaves the page alone", async ({ page, request }) => {
    const account = await signedInAt(page, request, "new");
    await expect(todayHeading(page, account.name)).toBeVisible();
    await blurFocus(page);
    for (const chord of ["Meta+n", "Control+n", "Alt+n", "Shift+N"]) {
        await page.keyboard.press(chord);
        await expect(page, `${chord} stays on Today`).toHaveURL(/\/$/);
    }
    await expect(todayHeading(page, account.name)).toBeVisible();
    // A bare N still works afterwards, so the presses above reached the page.
    await page.keyboard.press("n");
    await expect(page).toHaveURL(/\/new$/);
});

test("N does nothing in Ground rules' fields", async ({ page, request }) => {
    await signedInAt(page, request, "new", "/rules");
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
    const limit = page.getByLabel("Send at most");
    await limit.focus();
    await page.keyboard.press("n");
    await expect(page).toHaveURL(/\/rules$/);
    await page.getByLabel("Time zone").focus();
    await page.keyboard.press("n");
    await expect(page).toHaveURL(/\/rules$/);
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
});

test("N does nothing on the public pages", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();
    await blurFocus(page);
    await page.keyboard.press("n");
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();

    await page.goto("/signin");
    await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
    await blurFocus(page);
    await page.keyboard.press("n");
    await expect(page).toHaveURL(/\/signin$/);
    await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
});

test("the sidebar links open each screen", async ({ page, request }) => {
    await signedInAt(page, request, "drafting");
    const sidebar = page.getByRole("complementary", { name: "Sidebar" });

    await sidebar.getByRole("link", { name: /Needs you/ }).click();
    await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();

    await sidebar.getByRole("link", { name: /Ground rules/ }).click();
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
    await sidebar.getByRole("link", { name: /Settings/ }).click();
    await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();

    await sidebar.getByRole("link", { name: /New search/ }).click();
    await expect(page).toHaveURL(/\/new$/);

    await sidebar.getByRole("navigation", { name: "Searches" }).getByRole("link").first().click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
        "Senior Backend Engineer, Payments",
    );
    await expect(page.getByRole("log", { name: "Conversation" })).toBeVisible();

    await sidebar.getByRole("link", { name: "Today", exact: true }).first().click();
    await expect(page).toHaveURL(/\/$/);
});

test("a search that isn't the recruiter's, and an unknown address, say so", async ({
    page,
    request,
}) => {
    await signedInAt(page, request, "new", "/searches/0193e0c4-0000-7000-8000-000000000000");
    await expect(page.getByRole("heading", { name: "Search not found" })).toBeVisible();
    await page.getByRole("link", { name: "Go to Today" }).click();
    await expect(page).toHaveURL(/\/$/);

    await page.goto("/no/such/page");
    await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
});

test("when the search list fails, the sidebar says so, Today's needs card still loads, and a search still opens", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "active");
    // Only the list fails; /api/me and everything else reach the real API. A server error on
    // this one route is a failure the real stack can't produce on demand.
    await page.route(
        (url) => url.pathname === "/api/searches",
        (route) =>
            route.fulfill({
                status: 500,
                contentType: "text/plain",
                body: "Internal Server Error",
            }),
    );
    await openAs(page, account);
    await expect(todayHeading(page, account.name)).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Searches" })).toHaveText(
        "Searches couldn't be loaded. Reload the page to try again.",
    );
    // The needs card reads its own counts, so it doesn't depend on the list.
    await expect(page.getByRole("region", { name: "Needs you" })).toHaveAttribute(
        "data-need",
        "true",
    );

    // A search's own page reads the search itself, so it opens without the list.
    const [first] = await searchesOf(request, account);
    if (!first) throw new Error("the active demo stage has searches");
    await page.goto(`/searches/${first.id}`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(first.title);
    await expect(page.getByRole("log", { name: "Conversation" })).toBeVisible();
});

test("a search page shows the conversation loading until it arrives", async ({ page, request }) => {
    const account = await newAccount(request, "drafting");
    const [search] = await ok(apiAs(request, account).GET("/api/searches"));
    expect(search).toBeDefined();

    // Hold the real thread request until the loading state has been seen, then let it through.
    let release: (() => void) | undefined;
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route(
        (url) => url.pathname === "/api/messages",
        async (route) => {
            await held;
            await route.continue();
        },
    );
    await openAs(page, account, `/searches/${must(search).id}`);
    await expect(page.getByText("Loading the conversation.")).toBeVisible();
    must(release)();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(must(search).title);
    await expect(page.getByRole("log", { name: "Conversation" })).toBeVisible();
    await expect(page.getByText("Loading the conversation.")).toHaveCount(0);
});

test("the sidebar collapses and stays collapsed after a reload", async ({ page, request }) => {
    await signedInAt(page, request, "new");
    await page.getByRole("button", { name: "Collapse sidebar" }).click();
    await expect(page.getByRole("button", { name: "Expand sidebar" })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("button", { name: "Expand sidebar" })).toBeVisible();
    await page.getByRole("button", { name: "Expand sidebar" }).click();
    await expect(page.getByRole("button", { name: "Collapse sidebar" })).toBeVisible();
});

test("on a phone the sidebar opens as a drawer and closes with Escape", async ({
    page,
    request,
}) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const account = await signedInAt(page, request, "new");
    await expect(todayHeading(page, account.name)).toBeVisible();
    await expect(page.getByRole("complementary", { name: "Sidebar" })).toBeHidden();
    await page.getByRole("button", { name: "Open menu" }).click();
    await expect(page.getByRole("complementary", { name: "Sidebar" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("complementary", { name: "Sidebar" })).toBeHidden();
    await page.getByRole("button", { name: "Open menu" }).click();
    await page
        .getByRole("complementary", { name: "Sidebar" })
        .getByRole("link", { name: /Settings/ })
        .click();
    await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
    await expect(page.getByRole("complementary", { name: "Sidebar" })).toBeHidden();
});

for (const scheme of ["light", "dark"] as const) {
    test(`the shell follows a ${scheme} system theme`, async ({ page, request }) => {
        await page.emulateMedia({ colorScheme: scheme });
        await followSystemTheme(page);
        const account = await signedInAt(page, request, "active");
        await expect(todayHeading(page, account.name)).toBeVisible();
        await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
        const background = await page
            .locator("main")
            .evaluate((el) => getComputedStyle(el).backgroundColor);
        expect(background).toBe(scheme === "dark" ? "rgb(15, 16, 18)" : "rgb(255, 255, 255)");

        // The not-found screen renders inside the themed shell too.
        await page.goto("/nope");
        const missing = page.getByRole("heading", { name: "Page not found" });
        await expect(missing).toBeVisible();
        await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
        expect(
            await page.locator("main").evaluate((el) => getComputedStyle(el).backgroundColor),
        ).toBe(scheme === "dark" ? "rgb(15, 16, 18)" : "rgb(255, 255, 255)");
        expect(await missing.evaluate((el) => getComputedStyle(el).color)).toBe(
            scheme === "dark" ? "rgb(236, 236, 238)" : "rgb(17, 19, 23)",
        );
    });
}

test("collapsed, the sidebar still opens each screen and says when something needs the recruiter", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "active");
    await expect(todayHeading(page, account.name)).toBeVisible();
    await page.getByRole("button", { name: "Collapse sidebar" }).click();
    const side = page.getByRole("complementary", { name: "Sidebar" });
    expect((await side.boundingBox())?.width).toBeLessThanOrEqual(61);
    // The count can't show at 60px, so the link's name carries it and an amber dot marks it.
    const needsLink = side.getByRole("link", { name: /^Needs you, \d+ waiting$/ });
    await expect(needsLink).toBeVisible();
    await expect(needsLink.getByTestId("waiting-dot")).toBeVisible();
    await needsLink.click();
    await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();
    await expect(needsLink).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("button", { name: "Expand sidebar" })).toBeVisible();

    await side.getByRole("link", { name: "Ground rules" }).click();
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
    await side.getByRole("link", { name: "New search" }).click();
    await expect(page).toHaveURL(/\/new$/);
    await side.getByRole("link", { name: "Settings" }).click();
    await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
    await side.getByRole("link", { name: "Today" }).first().click();
    await expect(todayHeading(page, account.name)).toBeVisible();
    // It stays collapsed across a reload.
    await page.reload();
    await expect(page.getByRole("button", { name: "Expand sidebar" })).toBeVisible();
});

test("collapsed, a recruiter with nothing waiting sees no dot", async ({ page, request }) => {
    await signedInAt(page, request, "new");
    await page.getByRole("button", { name: "Collapse sidebar" }).click();
    const side = page.getByRole("complementary", { name: "Sidebar" });
    await expect(side.getByRole("link", { name: "Needs you", exact: true })).toBeVisible();
    await expect(side.getByTestId("waiting-dot")).toHaveCount(0);
});
