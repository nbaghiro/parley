import type { Locator, Page } from "@playwright/test";

import {
    expect,
    test,
    apiAs,
    ok,
    followSystemTheme,
    MARKETING_HEADING,
    newAccount,
    openAs,
    parleyTurns,
    peopleIn,
    personSheet,
    replied,
    reviewItems,
    searchesOf,
    sidebar,
    signedInAt,
    thread,
    todayHeading,
    type SeededAccount,
} from "./helpers";
import { must } from "../src/test/helpers";

/* The signed-in shell on the real stack: Today, the sidebar and its counts, keyboard shortcuts,
   the command panel, not found, the search list failing or still loading, each screen's Try
   again after a failed load, the phone drawer, and both themes. */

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
    // Clicking the question takes the cursor out of the composer.
    await todayHeading(page, account.name).click();
    await page.keyboard.press("n");
    await expect(page).toHaveURL(/\/new$/);
    await expect(page.getByRole("heading", { name: "New search", level: 1 })).toBeVisible();
});

test("N with a modifier leaves the page alone", async ({ page, request }) => {
    const account = await signedInAt(page, request, "new");
    await todayHeading(page, account.name).click();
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
    await page.getByRole("heading", { name: MARKETING_HEADING }).click();
    await page.keyboard.press("n");
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();

    await page.goto("/signin");
    await page.getByRole("heading", { name: "Sign in", exact: true }).click();
    await page.keyboard.press("n");
    await expect(page).toHaveURL(/\/signin$/);
    await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
});

test("the sidebar links open each screen", async ({ page, request }) => {
    await signedInAt(page, request, "drafting");
    const sidebar = page.getByRole("complementary", { name: "Sidebar" });

    await sidebar.getByRole("link", { name: /Needs you/ }).click();
    await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();

    await sidebar.getByRole("link", { name: "People", exact: true }).click();
    await expect(page).toHaveURL(/\/people$/);
    await expect(page.getByRole("heading", { name: "People", level: 1 })).toBeVisible();
    await expect(sidebar.getByRole("link", { name: "People", exact: true })).toHaveAttribute(
        "aria-current",
        "page",
    );

    await sidebar.getByRole("link", { name: "Activity", exact: true }).click();
    await expect(page).toHaveURL(/\/activity$/);
    await expect(page.getByRole("heading", { name: "Activity", level: 1 })).toBeVisible();

    await sidebar.getByRole("link", { name: /Ground rules/ }).click();
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
    await sidebar.getByRole("link", { name: /Settings/ }).click();
    await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();

    await sidebar.getByRole("link", { name: /New search/ }).click();
    await expect(page).toHaveURL(/\/new$/);
    await expect(page.getByRole("heading", { name: "New search", level: 1 })).toBeVisible();
    await expect(sidebar.getByRole("link", { name: /New search/ })).toHaveAttribute(
        "aria-current",
        "page",
    );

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

    // Hold the real thread request (GET /api/turns?search=) until the loading state has been
    // seen, then let it through.
    let release!: () => void;
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route(
        (url) => url.pathname === "/api/turns" && url.searchParams.has("search"),
        async (route) => {
            await held;
            await route.continue();
        },
    );
    await openAs(page, account);
    await sidebar(page).getByRole("navigation", { name: "Searches" }).getByRole("link").click();
    const loading = page.getByText("Loading the conversation.");
    await expect(loading).toBeVisible();
    await expect(thread(page)).toHaveCount(0);
    release();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(must(search).title);
    await expect(thread(page)).toBeVisible();
    await expect(parleyTurns(page).first()).toBeVisible();
    await expect(loading).toHaveCount(0);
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

test("on a phone the sidebar opens as a drawer and closes with Escape, a tap beside it, or a link", async ({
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

    // The dimmed page to the right of the 260px drawer closes it.
    await page.getByRole("button", { name: "Open menu" }).click();
    await expect(page.getByRole("complementary", { name: "Sidebar" })).toBeVisible();
    await page.getByRole("button", { name: "Close menu" }).click({ position: { x: 340, y: 420 } });
    await expect(page.getByRole("complementary", { name: "Sidebar" })).toBeHidden();
    await expect(todayHeading(page, account.name)).toBeVisible();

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

    await side.getByRole("link", { name: "People" }).click();
    await expect(page.getByRole("heading", { name: "People", level: 1 })).toBeVisible();
    await side.getByRole("link", { name: "Activity" }).click();
    await expect(page.getByRole("heading", { name: "Activity", level: 1 })).toBeVisible();
    await side.getByRole("link", { name: "Ground rules" }).click();
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
    // The top control is the New search link, an icon with its name and shortcut on hover.
    const newSearch = side.getByRole("link", { name: "New search" });
    await expect(newSearch).toHaveAttribute("title", "New search (N)");
    await newSearch.click();
    await expect(page).toHaveURL(/\/new$/);
    await expect(page.getByRole("heading", { name: "New search", level: 1 })).toBeVisible();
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

test("the sidebar's Sign out ends the session, and a reload stays signed out", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new");
    await expect(todayHeading(page, account.name)).toBeVisible();
    await expect(sidebar(page)).toContainText(account.email);
    await sidebar(page).getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/signin$/);
    await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
    await expect(sidebar(page)).toHaveCount(0);
    await page.reload();
    await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
    await expect(sidebar(page)).toHaveCount(0);
});

test("the sidebar's logo opens the public home page, and Open Parley comes back to Today", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new");
    await sidebar(page).getByRole("link", { name: "Parley home page" }).click();
    await expect(page).toHaveURL(/\/home$/);
    await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();
    await page.getByRole("link", { name: "Open Parley" }).click();
    await expect(todayHeading(page, account.name)).toBeVisible();
});

/** The command panel, opened with ⌘K (Ctrl+K off a Mac). */
async function openCommand(page: Page): Promise<Locator> {
    await page.keyboard.press("ControlOrMeta+k");
    const panel = page.getByRole("dialog", { name: "Search Parley" });
    await expect(panel).toBeVisible();
    await expect(panel.getByRole("textbox", { name: "Search Parley" })).toBeFocused();
    return panel;
}

function results(panel: Locator): Locator {
    return panel.getByRole("listbox", { name: "Results" }).getByRole("option");
}

test("⌘K opens the command panel: typing narrows it, arrow keys and Enter open a page, and Escape closes it", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "active");
    await expect(todayHeading(page, account.name)).toBeVisible();

    let panel = await openCommand(page);
    await page.keyboard.type("rules");
    await expect(results(panel)).toHaveText(["Ground rules", "Start a new search: “rules”"]);
    await expect(results(panel).first()).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("Enter");
    await expect(panel).toBeHidden();
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();

    // With nothing typed it lists the pages first; the arrows move the highlight, and wrap.
    panel = await openCommand(page);
    const options = results(panel);
    await expect(options.first()).toHaveText("New search");
    await expect(options.first()).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("ArrowUp");
    await expect(options.last()).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("ArrowDown");
    for (let i = 0; i < 4; i++) await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowUp");
    await expect(panel.getByRole("option", { selected: true })).toHaveText("People");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/people$/);
    await expect(page.getByRole("heading", { name: "People", level: 1 })).toBeVisible();

    // Escape closes it where it is; so does ⌘K again.
    panel = await openCommand(page);
    await page.keyboard.type("settings");
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
    await expect(page).toHaveURL(/\/people$/);
    panel = await openCommand(page);
    await page.keyboard.press("ControlOrMeta+k");
    await expect(panel).toBeHidden();

    // A query that matches nothing says what to try.
    panel = await openCommand(page);
    await page.keyboard.type("zz");
    await expect(panel).toContainText("Nothing matches. Try a name, a company or a search title.");
    await page.keyboard.press("Escape");
});

test("the command panel opens a search, and finds a person across searches and opens their sheet", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "outreach");
    const ines = must(
        (await peopleIn(request, account)).find(
            (r) =>
                r.name === "Ines Moreau" && r.search_title === "Senior Backend Engineer, Payments",
        ),
    );
    const ledger = must(
        (await searchesOf(request, account)).find((s) => s.title.includes("Ledger")),
    );
    await openAs(page, account);
    await expect(todayHeading(page, account.name)).toBeVisible();

    let panel = await openCommand(page);
    await page.keyboard.type("ledger");
    await panel.getByRole("option", { name: new RegExp(`^${ledger.title}`) }).click();
    await expect(panel).toBeHidden();
    await expect(page).toHaveURL(new RegExp(`/searches/${ledger.id}$`));
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(ledger.title);

    // People come from the API a moment after typing stops, one row per search they're in.
    panel = await openCommand(page);
    await page.keyboard.type("Ines");
    const people = results(panel).filter({ hasText: "Ines Moreau" });
    await expect(people).toHaveCount(2);
    await people.filter({ hasText: "Senior Backend Engineer, Payments" }).click();
    await expect(panel).toBeHidden();
    await expect(page).toHaveURL(new RegExp(`candidate=${ines.candidate_id}`));
    await expect(
        personSheet(page).getByRole("heading", { name: "Ines Moreau", level: 2 }),
    ).toBeVisible();
});

test("the command panel starts a new search from what was typed, in its own thread", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new");
    await expect(todayHeading(page, account.name)).toBeVisible();
    const words = "Staff Data Engineer in Vancouver";
    const panel = await openCommand(page);
    await page.keyboard.type(words);
    const start = panel.getByRole("option", { name: `Start a new search: “${words}”` });
    await expect(start).toBeVisible();
    await expect(results(panel)).toHaveCount(1);
    await page.keyboard.press("Enter");

    await expect(page).toHaveURL(/\/searches\/[^/?]+$/);
    await expect(
        thread(page)
            .getByRole("article", { name: /, you$/ })
            .filter({ hasText: words }),
    ).toBeVisible();
    await replied(page);
    await expect(parleyTurns(page).first()).toBeVisible();
    const [search] = await searchesOf(request, account);
    expect(page.url()).toContain(must(search).id);
    await expect(
        sidebar(page).getByRole("navigation", { name: "Searches" }).getByRole("link"),
    ).toHaveCount(1);
});

/** Answers the page's requests that `matches` with a server error until the returned function
    is called, after which they reach the real API again. */
async function failUntilRetried(page: Page, matches: (url: URL) => boolean): Promise<() => void> {
    let failing = true;
    await page.route(matches, (route) =>
        failing
            ? route.fulfill({
                  status: 500,
                  contentType: "text/plain",
                  body: "Internal Server Error",
              })
            : route.continue(),
    );
    return () => {
        failing = false;
    };
}

const at = (path: string) => (url: URL) => url.pathname === path;

/** A screen that fails to load, how the recruiter gets there, and what shows once it loads. */
const RETRIES: {
    what: string;
    fails: (url: URL) => boolean;
    alert: string;
    open: (page: Page, account: SeededAccount) => Promise<void>;
    loaded: (page: Page) => Locator;
}[] = [
    {
        what: "Today's summary",
        fails: at("/api/today"),
        alert: "Today's summary couldn't be loaded.",
        open: async (page, account) => {
            await expect(todayHeading(page, account.name)).toBeVisible();
        },
        loaded: (page) => page.getByTestId("today-date").filter({ hasText: /\S/ }),
    },
    {
        what: "a search's conversation",
        fails: (url) => url.pathname === "/api/turns" && url.searchParams.has("search"),
        alert: "The conversation couldn't be loaded.",
        open: async (page) => {
            await sidebar(page)
                .getByRole("navigation", { name: "Searches" })
                .getByRole("link")
                .first()
                .click();
        },
        loaded: (page) => thread(page).getByRole("article").first(),
    },
    {
        what: "Needs you",
        fails: at("/api/needs"),
        alert: "What needs you couldn't be loaded.",
        open: async (page) => {
            await sidebar(page)
                .getByRole("link", { name: /^Needs you/ })
                .click();
        },
        loaded: (page) => reviewItems(page).first(),
    },
    {
        what: "People",
        fails: at("/api/people"),
        alert: "People couldn't be loaded.",
        open: async (page) => {
            await sidebar(page).getByRole("link", { name: "People", exact: true }).click();
        },
        loaded: (page) => page.getByRole("list", { name: "People" }).getByRole("listitem").first(),
    },
    {
        what: "Activity",
        fails: at("/api/activity"),
        alert: "Activity couldn't be loaded.",
        open: async (page) => {
            await sidebar(page).getByRole("link", { name: "Activity", exact: true }).click();
        },
        loaded: (page) => page.getByRole("main").locator("time").first(),
    },
    {
        what: "today's sends on Ground rules",
        fails: at("/api/settings/usage"),
        alert: "Today's sends couldn't be loaded.",
        open: async (page) => {
            await sidebar(page).getByRole("link", { name: "Ground rules" }).click();
        },
        loaded: (page) => page.getByTestId("quiet-now"),
    },
    {
        what: "the recent decisions on Ground rules",
        fails: (url) =>
            url.pathname === "/api/decisions" && url.searchParams.get("status") === "resolved",
        alert: "The recent decisions couldn't be loaded.",
        open: async (page) => {
            await sidebar(page).getByRole("link", { name: "Ground rules" }).click();
        },
        loaded: (page) =>
            page
                .getByRole("region", { name: "Recent decisions" })
                .getByRole("list", { name: "Decisions" })
                .or(page.getByText("No decisions yet.")),
    },
    {
        what: "the never-contact list",
        fails: at("/api/never-contact"),
        alert: "The list couldn't be loaded.",
        open: async (page) => {
            await sidebar(page).getByRole("link", { name: "Ground rules" }).click();
        },
        loaded: (page) =>
            page
                .getByRole("region", { name: "Never contact" })
                .getByRole("list", { name: "Never contact" }),
    },
    {
        what: "the person sheet",
        fails: (url) =>
            url.pathname === "/api/cards" &&
            url.searchParams.getAll("ref").some((r) => r.startsWith("person:candidate:")),
        alert: "This person couldn't be loaded.",
        open: async (page) => {
            await sidebar(page).getByRole("link", { name: "People", exact: true }).click();
            await page.getByRole("list", { name: "People" }).getByRole("button").first().click();
        },
        loaded: (page) =>
            personSheet(page)
                .getByRole("heading", { level: 2 })
                .filter({ hasNotText: /^Person$/ }),
    },
    {
        what: "the person sheet's timeline",
        fails: (url) =>
            url.pathname.startsWith("/api/people/") && url.pathname.endsWith("/timeline"),
        alert: "This person's messages couldn't be loaded.",
        open: async (page) => {
            await sidebar(page).getByRole("link", { name: "People", exact: true }).click();
            await page.getByRole("list", { name: "People" }).getByRole("button").first().click();
        },
        loaded: (page) => {
            const timeline = personSheet(page).getByRole("region", { name: "Timeline" });
            return timeline
                .getByRole("list", { name: "Sent, received and scheduled" })
                .or(timeline.getByText("Nothing drafted or sent yet."));
        },
    },
];

for (const { what, fails, alert, open, loaded } of RETRIES) {
    test(`when ${what} fails to load it says so, and Try again loads it`, async ({
        page,
        request,
    }) => {
        const account = await newAccount(request, "active");
        const recover = await failUntilRetried(page, fails);
        await openAs(page, account);
        await open(page, account);
        const shown = page.getByRole("alert").filter({ hasText: alert });
        await expect(shown).toBeVisible();
        recover();
        await shown.locator("xpath=..").getByRole("button", { name: "Try again" }).click();
        await expect(page.getByRole("alert").filter({ hasText: alert })).toHaveCount(0);
        await expect(loaded(page)).toBeVisible();
    });
}
