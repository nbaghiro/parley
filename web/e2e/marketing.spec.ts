import type { Page } from "@playwright/test";

import { expect, test, followSystemTheme, MARKETING_HEADING, expectNoSideScroll } from "./helpers";

/* The marketing page at "/" for signed-out visitors, on the real stack. */

const TRIAL = /Start your \d+-day trial/;

test("a signed-out visitor sees the marketing page with the product demo", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();
    await expect(page.getByRole("button", { name: "Pause demo" })).toBeVisible();
    await page.getByRole("button", { name: "Pause demo" }).click();
    await expect(page.getByRole("button", { name: "Play demo" })).toBeVisible();
});

test("the marketing page links to sign-up and sign-in, and back home", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("banner").getByRole("link", { name: TRIAL }).click();
    await expect(page).toHaveURL(/\/signup$/);
    await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
    await page.getByRole("link", { name: "Parley home" }).click();
    await expect(page).toHaveURL(/\/$/);
    await page.getByRole("banner").getByRole("link", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/signin$/);
    await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
});

for (const scheme of ["light", "dark"] as const) {
    test(`the marketing page and sign-in stay light under a ${scheme} system theme`, async ({
        page,
    }) => {
        await page.emulateMedia({ colorScheme: scheme });
        // Even for someone who set the app to follow the system, the public pages stay light.
        await followSystemTheme(page);
        await page.goto("/");
        const heading = page.getByRole("heading", { name: MARKETING_HEADING });
        await expect(heading).toBeVisible();
        await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
        await expect(page.locator("main").locator("xpath=..")).toHaveAttribute(
            "data-theme",
            "light",
        );

        await page.goto("/signin");
        const signIn = page.getByRole("heading", { name: "Sign in", exact: true });
        await expect(signIn).toBeVisible();
        await expect(page.locator('div[data-theme="light"]').filter({ has: signIn })).toHaveCount(
            1,
        );
    });
}

/** The hero: the page's heading and the two calls to action under it. */
function hero(page: Page) {
    return page.getByRole("region", { name: MARKETING_HEADING });
}

test("the hero's trial and How it works links open sign-up and the how it works page", async ({
    page,
}) => {
    await page.goto("/");
    await hero(page).getByRole("link", { name: TRIAL }).click();
    await expect(page).toHaveURL(/\/signup$/);
    await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
    await page.goBack();
    await hero(page).getByRole("link", { name: "How it works" }).click();
    await expect(page).toHaveURL(/\/how-it-works$/);
    await expect(
        page.getByRole("heading", {
            level: 1,
            name: "From the first message to the first reply",
        }),
    ).toBeVisible();
});

test("the control section lists what stays with the recruiter, and each control can be picked", async ({
    page,
}) => {
    await page.goto("/");
    const section = page.getByRole("region", {
        name: "Parley does the legwork. Decisions stay with you.",
    });
    for (const title of ["Approval", "Your accounts", "Where people came from", "Hand-offs"]) {
        await expect(section.getByRole("button", { name: new RegExp(title) })).toBeVisible();
    }
    await expect(
        section.getByText("Nothing sends until you approve it.", { exact: false }),
    ).toBeVisible();
    const handOffs = section.getByRole("button", { name: /Hand-offs/ });
    await handOffs.click();
    await expect(handOffs).toHaveAttribute("aria-pressed", "true");
});

test("What the demo shows lists each chapter of the demo", async ({ page }) => {
    await page.goto("/");
    const chapters = page.getByRole("list", { name: "What the demo shows" });
    await expect(chapters).toBeVisible();
    const items = chapters.getByRole("listitem");
    expect(await items.count()).toBeGreaterThanOrEqual(3);
    for (const item of await items.all())
        await expect(item.getByRole("heading", { level: 3 })).not.toBeEmpty();
});

test("on a phone the home page fits, with the main nav and the hero's calls to action on screen", async ({
    page,
}) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();
    await expectNoSideScroll(page);
    await expect(page.getByRole("navigation", { name: "Main" })).toBeInViewport({ ratio: 1 });
    await expect(hero(page).getByRole("link", { name: TRIAL })).toBeInViewport();
    await expect(hero(page).getByRole("link", { name: "How it works" })).toBeInViewport();
    await expect(page.getByRole("banner").getByRole("link", { name: TRIAL })).toBeVisible();
});

test("with reduced motion the product demo is still, with no pause control", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/");
    const demo = page.getByRole("region", { name: "Product demo" });
    await expect(demo).toBeVisible();
    // demo.css hides the play and pause control and stops every animation, with each part shown.
    await expect(page.getByRole("button", { name: "Pause demo" })).toBeHidden();
    const animated = await demo.evaluate((el) =>
        [
            ...el.querySelectorAll<HTMLElement>(
                ".pd-item, .pd-thread, .pd-person, .pd-badge, .pd-dot",
            ),
        ]
            .map((node) => getComputedStyle(node).animationName)
            .filter((name) => name !== "none"),
    );
    expect(animated).toEqual([]);
    const hidden = await demo.evaluate(
        (el) =>
            [...el.querySelectorAll<HTMLElement>(".pd-person, .pd-badge")].filter(
                (node) => getComputedStyle(node).opacity !== "1",
            ).length,
    );
    expect(hidden).toBe(0);
});

test("without reduced motion the product demo plays", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await page.goto("/");
    const demo = page.getByRole("region", { name: "Product demo" });
    await expect(page.getByRole("button", { name: "Pause demo" })).toBeVisible();
    const animated = await demo.evaluate(
        (el) =>
            [...el.querySelectorAll<HTMLElement>(".pd-item")].filter(
                (node) => getComputedStyle(node).animationName !== "none",
            ).length,
    );
    expect(animated).toBeGreaterThan(0);
});

test("the public pages open signed out and link to each other", async ({ page }) => {
    await page.goto("/pricing");
    await expect(
        page.getByRole("heading", { name: "One plan with everything in it" }),
    ).toBeVisible();
    await page
        .getByRole("navigation", { name: "Main" })
        .getByRole("link", { name: "How it works" })
        .click();
    await expect(page).toHaveURL(/\/how-it-works$/);
    await expect(
        page.getByRole("heading", {
            name: "From the first message to the first reply",
        }),
    ).toBeVisible();
    for (const [name, heading] of [
        ["Privacy Policy", "Privacy Policy"],
        ["Terms of Service", "Terms of Service"],
        ["Contact", "Get in touch"],
        ["Security and data", "How Parley handles your accounts and your candidates"],
    ] as const) {
        await page.getByRole("contentinfo").getByRole("link", { name }).click();
        await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
    }
});

test("the security page describes sign-in as it works: a password, a code or Google", async ({
    page,
}) => {
    await page.goto("/security");
    const signIn = page.locator("#sign-in");
    await expect(signIn).toContainText("a password, a one-time email code or Google");
    await expect(signIn).toContainText("held by our sign-in provider, Neon");
    await expect(page.getByRole("main")).not.toContainText("no Parley password");
    await expect(page.getByRole("main")).not.toContainText("has none of its own");
    await expect(
        page.getByRole("heading", { name: "Your Google password stays with Google" }),
    ).toBeVisible();
});

test("the security and privacy pages match the product: no provider keys, LinkedIn sent by hand, deletion in Settings", async ({
    page,
}) => {
    await page.goto("/security");
    const main = page.getByRole("main");
    await expect(main).not.toContainText(/provider key/i);
    await expect(page.getByRole("heading", { name: "Keys and connections" })).toHaveCount(0);
    await expect(page.locator("#gmail")).toContainText("Parley encrypts your Gmail grant");
    await expect(page.locator("#linkedin")).toContainText("send it from LinkedIn yourself");
    await expect(page.locator("#deleting")).toContainText(
        "Delete your account at the foot of Settings",
    );

    await page.goto("/privacy");
    await expect(main).not.toContainText(/provider key/i);
    await expect(page.locator("#rights")).toContainText(
        "To delete your account, use Delete account at the foot of Settings",
    );
    await expect(page.locator("#providers")).not.toContainText("connected account");
});

test("no public page says Parley connects to LinkedIn or sends and reads messages there", async ({
    page,
}) => {
    const claims = [
        /connect (?:your )?LinkedIn/i,
        /messages from your (?:own )?LinkedIn/i,
        /replies on Gmail and LinkedIn/i,
        /From your LinkedIn/,
    ];
    for (const path of ["/", "/how-it-works", "/pricing", "/security", "/privacy", "/terms"]) {
        await page.goto(path);
        const main = page.getByRole("main");
        await expect(main).toContainText("InMail");
        for (const claim of claims) await expect(main).not.toContainText(claim);
    }
    await page.goto("/pricing");
    await expect(page.getByRole("main")).toContainText(
        "Parley drafts connection notes and InMails, and you copy them, send them from your own LinkedIn account and mark them sent.",
    );
});

test("the public pages list the parleyhq.ai addresses", async ({ page }) => {
    for (const [path, addresses] of [
        ["/contact", ["support@parleyhq.ai", "privacy@parleyhq.ai"]],
        ["/privacy", ["privacy@parleyhq.ai"]],
        ["/terms", ["support@parleyhq.ai"]],
        ["/security", ["privacy@parleyhq.ai"]],
    ] as const) {
        await page.goto(path);
        for (const address of addresses)
            await expect(
                page.getByRole("main").locator(`a[href="mailto:${address}"]`).first(),
            ).toHaveText(address);
        await expect(page.getByRole("main")).not.toContainText("galleo.app");
    }
});
