import type { Locator } from "@playwright/test";

import {
    expect,
    test,
    apiAs,
    ok,
    thread,
    newAccount,
    todayHeading,
    openAs,
    openDemoAccounts,
    openSearchMenu,
    peopleIn,
    reviewItems,
    personSheet,
    send,
    sidebar,
    signedInAt,
    uniqueEmail,
    expectStatus,
    expectNoSideScroll,
    MARKETING_HEADING,
} from "./helpers";
import { must } from "../src/test/helpers";

/* Every screen at phone width (390 by 844), on the real stack: nothing scrolls sideways, and the
   screen's main control can be reached and used. The sidebar drawer (shell.spec) and the
   unsubscribe page (unsubscribe.spec) have their own phone tests, and marketing.spec checks the
   home page's calls to action; the home page's header and hero layout is checked here. */

const PHONE = { width: 390, height: 844 };

test.beforeEach(async ({ page }) => {
    await page.setViewportSize(PHONE);
});

/** The element sits inside the phone's width. */
async function expectInsideWidth(locator: Locator): Promise<void> {
    const box = await locator.boundingBox();
    expect(box, "the element should be on screen").not.toBeNull();
    expect(must(box).x).toBeGreaterThanOrEqual(0);
    expect(must(box).x + must(box).width).toBeLessThanOrEqual(PHONE.width + 0.5);
}

test("the home page on a phone: a two-row header, then the headline and the trial near the top", async ({
    page,
}) => {
    await page.goto("/");
    const heading = page.getByRole("heading", { name: MARKETING_HEADING });
    await expect(heading).toBeVisible();
    await expectNoSideScroll(page);
    // The logo and the two buttons share the first row; the nav is the second.
    const banner = page.getByRole("banner");
    const brand = must(await banner.getByRole("link", { name: "Parley home" }).boundingBox());
    const signIn = must(await banner.getByRole("link", { name: "Sign in" }).boundingBox());
    const nav = must(await banner.getByRole("navigation", { name: "Main" }).boundingBox());
    expect(Math.abs(signIn.y + signIn.height / 2 - (brand.y + brand.height / 2))).toBeLessThan(4);
    expect(nav.y).toBeGreaterThan(brand.y + brand.height - 1);
    expect(must(await heading.boundingBox()).y).toBeLessThan(200);
    const hero = page.getByRole("region", { name: MARKETING_HEADING });
    await expect(hero.getByRole("link", { name: /Start your \d+-day trial/ })).toBeInViewport({
        ratio: 1,
    });
});

test("Today on a phone: the question fits, and the composer sends", async ({ page, request }) => {
    const account = await signedInAt(page, request, "new");
    const question = todayHeading(page, account.name);
    await expect(question).toBeVisible();
    await expectNoSideScroll(page);
    await expectInsideWidth(question);
    // 44px on a wide screen, 34px on a phone so the question wraps in two or three lines.
    expect(await question.evaluate((el) => getComputedStyle(el).fontSize)).toBe("34px");
    const box = page.getByLabel("Message Parley");
    await expect(box).toBeInViewport();
    await expectInsideWidth(box);

    await send(page, "What can you do?");
    await expect(
        thread(page)
            .getByRole("article", { name: /, you$/ })
            .filter({ hasText: "What can you do?" }),
    ).toBeVisible();
    await expect(
        thread(page)
            .getByRole("article", { name: /^Parley/ })
            .first(),
    ).toBeVisible();
    await expectNoSideScroll(page);
    await expect(page.getByLabel("Message Parley")).toBeInViewport();
});

test("Needs you on a phone: the tabs fit, J moves through the cards and A approves a person", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "active");
    const { total } = await ok(apiAs(request, account).GET("/api/needs/count"));
    await openAs(page, account, "/needs");
    await expect(page.getByRole("heading", { name: "Needs you", level: 1 })).toBeVisible();
    await expect(reviewItems(page)).toHaveCount(total);
    await expectNoSideScroll(page);
    const tabs = page.getByRole("tablist", { name: "Kinds" });
    await expect(tabs).toBeVisible();
    await expectInsideWidth(tabs);

    await tabs.getByRole("tab", { name: /^People/ }).click();
    const card = reviewItems(page).first().locator('[data-card="person"]');
    await expect(card).toBeVisible();
    // The status pill takes its own line, so the name shows whole.
    const name = card.locator("header b").first();
    expect(await name.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
    await page.keyboard.press("j");
    const focused = await page.evaluate(
        () =>
            document.activeElement
                ?.closest("[data-review-item]")
                ?.getAttribute("data-review-item") ?? null,
    );
    expect(focused).toMatch(/^person:/);
    const item = page.locator(`[data-review-item="${must(focused)}"]`);
    await expect(item).toBeInViewport();
    await page.keyboard.press("a");
    await expect(item).toHaveAttribute("data-cleared", "true");
    await expect(page.getByTestId("needs-progress")).toHaveText(new RegExp(`^1 of \\d+ cleared$`));
    await expectNoSideScroll(page);
});

test("Settings on a phone: the fields fit and Save changes saves", async ({ page, request }) => {
    await signedInAt(page, request, "new", "/settings");
    await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
    await expectNoSideScroll(page);
    const address = page.getByLabel("Postal address");
    await expectInsideWidth(address);
    await address.fill("100 King St W, Toronto ON");
    await expectInsideWidth(page.getByLabel("Write my summary of the day at"));
    // The save button at the foot of the page, reached by scrolling.
    const save = page.getByRole("button", { name: "Save changes" }).last();
    await save.scrollIntoViewIfNeeded();
    await expectInsideWidth(save);
    await save.click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your settings are saved." }),
    ).toBeVisible();
    await expectNoSideScroll(page);
});

test("Ground rules on a phone: the limit, quiet hours and hand-off fields fit, and Save changes saves", async ({
    page,
    request,
}) => {
    await signedInAt(page, request, "new", "/rules");
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
    await expectNoSideScroll(page);
    for (const label of ["Send at most", "Don't send between", "Time zone", "New hand-off rule"]) {
        const field = page.getByLabel(label);
        await field.scrollIntoViewIfNeeded();
        await expectInsideWidth(field);
    }
    await expectInsideWidth(page.getByLabel("and", { exact: true }));
    await page.getByLabel("Send at most").fill("25");
    await page.getByLabel("Don't send between").fill("20:00");
    await page.getByLabel("New hand-off rule").fill("asks about relocation");
    const add = page.getByRole("button", { name: "Add", exact: true });
    await expectInsideWidth(add);
    await add.click();
    const save = page.getByRole("button", { name: "Save changes" }).last();
    await save.scrollIntoViewIfNeeded();
    await expectInsideWidth(save);
    await save.click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }),
    ).toBeVisible();
    await page.reload();
    await expect(page.getByLabel("Send at most")).toHaveValue("25");
    await expectNoSideScroll(page);
});

test("a search's header, pipeline strip and thread fit a phone, and the view switch opens Pipeline", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "active");
    const search = must(
        (await ok(apiAs(request, account).GET("/api/searches"))).find(
            (s) => s.status === "running",
        ),
    );
    await openAs(page, account, `/searches/${search.id}`);
    await expectStatus(page, /^Running/);
    await expect(thread(page)).toBeVisible();
    await expectNoSideScroll(page);
    await expect(page.getByLabel("Message Parley")).toBeInViewport();
    const menu = await openSearchMenu(page);
    await expectInsideWidth(menu.getByRole("list", { name: "Pipeline" }));
    await menu
        .getByRole("tablist", { name: "View" })
        .getByRole("tab", { name: "Pipeline" })
        .click();
    await expect(page.getByRole("list", { name: "People" })).toBeVisible();
    await expectNoSideScroll(page);
});

test("the person sheet covers the page on a phone, and Close returns to People", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "active");
    const [person] = await peopleIn(request, account);
    await openAs(page, account);
    await page.getByRole("button", { name: "Open menu" }).click();
    await sidebar(page).getByRole("link", { name: "People", exact: true }).click();
    await page
        .getByRole("list", { name: "People" })
        .getByRole("button", { name: new RegExp(`^${must(person).name}`) })
        .first()
        .click();
    await expect(page).toHaveURL(new RegExp(`candidate=${must(person).candidate_id}`));
    const sheet = personSheet(page);
    await expect(sheet.getByRole("heading", { name: must(person).name, level: 2 })).toBeVisible();
    const box = await sheet.boundingBox();
    expect(box).toMatchObject({ x: 0, y: 0, width: PHONE.width, height: PHONE.height });
    await expectNoSideScroll(page);
    const close = sheet.getByRole("button", { name: "Close the sheet" });
    await expect(close).toBeInViewport();
    await close.click();
    await expect(sheet).toHaveCount(0);
    await expect(page.getByRole("list", { name: "People" })).toBeVisible();
    await expectNoSideScroll(page);
});

test("sign-up fits a phone, and creating an account lands on Today", async ({ page }) => {
    await page.goto("/signup");
    await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
    await expectNoSideScroll(page);
    await page.getByLabel("Name").fill("Riley Park");
    await page.getByLabel("Work email").fill(uniqueEmail("phone.signup"));
    await page.getByLabel("Password").fill("a phone password");
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await page.getByLabel("Code").fill("123456");
    const create = page.getByRole("button", { name: "Create account" });
    await expectInsideWidth(create);
    await create.click();
    await expect(todayHeading(page, "Riley Park")).toBeVisible();
    await expectNoSideScroll(page);
});

test("sign-in fits a phone, with the Sign in as list, and the form signs in", async ({ page }) => {
    await page.goto("/signin");
    await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
    await expectNoSideScroll(page);
    await openDemoAccounts(page);
    const demo = page.getByRole("region", { name: "Sign in as" });
    await demo.scrollIntoViewIfNeeded();
    await expectInsideWidth(demo);
    await page.getByLabel("Name").fill("Morgan Lee");
    await page.getByLabel("Work email").fill(uniqueEmail("phone.signin"));
    const submit = page.getByRole("button", { name: "Sign in", exact: true });
    await expectInsideWidth(submit);
    await submit.click();
    await expect(todayHeading(page, "Morgan Lee")).toBeVisible();
});
