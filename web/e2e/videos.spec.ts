import { expect, test } from "@playwright/test";

/* /videos: the hidden page of product videos, on the real stack. */

const TITLES = [
    "Start a search from Today",
    "Rewrite a reply in chat",
    "Ask the morning brief",
    "Review a shortlist",
    "Change ground rules in chat",
];

test("the videos page opens signed out, lists five videos and asks not to be indexed", async ({
    page,
}) => {
    await page.goto("/videos");
    await expect(page.getByRole("heading", { level: 1, name: "Product videos" })).toBeVisible();
    for (const title of TITLES)
        await expect(page.getByRole("heading", { level: 2, name: title })).toBeVisible();
    await expect(page.locator('meta[name="robots"]')).toHaveAttribute(
        "content",
        "noindex, nofollow",
    );
    await expect(page.getByRole("button", { name: "Pause video" }).first()).toBeVisible();
});

test("no public page links to the videos page", async ({ page }) => {
    for (const path of ["/", "/how-it-works", "/pricing", "/security", "/signin"]) {
        await page.goto(path);
        await expect(page.locator('a[href="/videos"]')).toHaveCount(0);
    }
});

test("with reduced motion each video shows its finished state and no play control", async ({
    page,
}) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/videos");
    await expect(page.getByRole("button", { name: /Pause video|Play video/ })).toHaveCount(0);
    // The last beat of the first video and of the rules video are on screen.
    await expect(
        page.getByText("I found 31 people and I'm scoring them against the plan now."),
    ).toBeVisible();
    await expect(
        page.getByText("These apply to every search. Parley checks them before anything sends."),
    ).toBeVisible();
});
