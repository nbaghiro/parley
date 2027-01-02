import type { Page } from "@playwright/test";

import {
    expect,
    test,
    apiAs,
    closeSearchMenu,
    newAccount,
    openAs,
    openSearchMenu,
    peopleIn,
    planCard,
    searchOf,
    searchesOf,
    sidebar,
    succeeds,
    thread,
    type SeededAccount,
} from "./helpers";
import { must } from "../src/test/helpers";

/* A search's page, reached from the sidebar the way a recruiter does: the menu under the title
   (opened from the chip, closed with Escape or a click beside it), the pipeline strip that opens
   each stage in the Pipeline view, Open the plan on a draft, the "/" shortcut to the composer,
   and earlier messages paging in at the top of a long thread. */

const PAYMENTS = "Senior Backend Engineer, Payments";

/** Signs in and opens the search from the sidebar. */
async function openSearch(page: Page, account: SeededAccount, title: string): Promise<void> {
    await openAs(page, account);
    await sidebar(page)
        .getByRole("navigation", { name: "Searches" })
        .getByRole("link", { name: title })
        .click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);
}

test("the search menu opens from the title and closes with Escape or a click beside it", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "outreach");
    await openSearch(page, account, PAYMENTS);
    const chip = page.getByTitle("About this search");
    const menu = page.getByRole("dialog", { name: "About this search" });

    await chip.click();
    await expect(menu).toBeVisible();
    await expect(chip).toHaveAttribute("aria-expanded", "true");
    await page.keyboard.press("Escape");
    await expect(menu).toBeHidden();

    await chip.click();
    await expect(menu).toBeVisible();
    const viewport = must(page.viewportSize());
    await page.mouse.click(viewport.width - 24, viewport.height - 24);
    await expect(menu).toBeHidden();
    await expect(chip).toHaveAttribute("aria-expanded", "false");
    await expect(thread(page)).toBeVisible();
});

test("the pipeline strip opens each stage in the Pipeline view, and the view switch comes back", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "outreach");
    const search = must((await searchesOf(request, account)).find((s) => s.title === PAYMENTS));
    const people = await peopleIn(request, account, search.id);
    const contacted = await peopleIn(request, account, search.id, "contacted");
    expect(contacted.length, "the outreach stage has people contacted").toBeGreaterThan(0);
    await openSearch(page, account, PAYMENTS);

    const strip = (await openSearchMenu(page)).getByRole("list", { name: "Pipeline" });
    await expect(strip.getByRole("button", { name: /Contacted$/ })).toHaveText(
        `${String(contacted.length)}Contacted`,
    );
    await strip.getByRole("button", { name: /Contacted$/ }).click();
    await expect(page.getByRole("dialog", { name: "About this search" })).toBeHidden();
    await expect(page).toHaveURL(/view=pipeline/);
    await expect(page).toHaveURL(/stage=contacted/);
    const tabs = page.getByRole("tablist", { name: "Stages" });
    await expect(tabs.getByRole("tab", { selected: true })).toHaveText(/^Contacted/);
    const list = page.getByRole("list", { name: "People" });
    await expect(list.getByRole("listitem")).toHaveCount(contacted.length);
    for (const row of contacted) await expect(list).toContainText(row.name);

    // Found is everyone in the search.
    await (
        await openSearchMenu(page)
    )
        .getByRole("list", { name: "Pipeline" })
        .getByRole("button", { name: /Found$/ })
        .click();
    await expect(tabs.getByRole("tab", { selected: true })).toHaveText(/^Everyone/);
    await expect(list.getByRole("listitem")).toHaveCount(people.length);

    await (
        await openSearchMenu(page)
    )
        .getByRole("tablist", { name: "View" })
        .getByRole("tab", { name: "Thread" })
        .click();
    await expect(page).not.toHaveURL(/view=/);
    await expect(thread(page)).toBeVisible();
});

test("a draft's menu opens the plan", async ({ page, request }) => {
    const account = await newAccount(request, "drafting");
    await openSearch(page, account, PAYMENTS);
    const menu = await openSearchMenu(page);
    // A draft has nothing in its pipeline yet, so there's no strip.
    await expect(menu.getByRole("list", { name: "Pipeline" })).toHaveCount(0);
    await menu.getByRole("button", { name: "Open the plan" }).click();
    await expect(page).toHaveURL(/view=plan/);
    await expect(planCard(page, PAYMENTS)).toBeVisible();
    await expect(thread(page)).toHaveCount(0);
});

test("/ puts the cursor in the search's composer, only in the thread view", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "drafting");
    await openSearch(page, account, PAYMENTS);
    const composer = page.getByLabel("Message Parley");
    // Clicking the recruiter's own message takes the cursor out of any field.
    await thread(page)
        .getByRole("article", { name: /, you$/ })
        .first()
        .click();
    await expect(composer).not.toBeFocused();
    await page.keyboard.press("/");
    await expect(composer).toBeFocused();
    await expect(composer).toHaveValue("");

    await (
        await openSearchMenu(page)
    )
        .getByRole("tablist", { name: "View" })
        .getByRole("tab", { name: "Plan" })
        .click();
    await expect(planCard(page, PAYMENTS)).toBeVisible();
    await page.keyboard.press("/");
    await expect(page).toHaveURL(/view=plan/);
    await expect(composer).toHaveCount(0);
});

test("a long thread opens on its latest messages, and Show earlier messages brings in the rest", async ({
    page,
    request,
}) => {
    test.slow();
    // The started search has four turns; 25 questions and their answers make it 54, past one page.
    const account = await newAccount(request, "started");
    const [search] = await searchesOf(request, account);
    const api = apiAs(request, account);
    for (let i = 1; i <= 25; i++) {
        await succeeds(
            api.POST("/api/chat", {
                body: {
                    search_id: must(search).id,
                    body: `Question ${String(i)}: how is it going?`,
                },
                parseAs: "text",
            }),
        );
    }

    await openSearch(page, account, PAYMENTS);
    const log = thread(page);
    await expect(log).toContainText("Question 25: how is it going?");
    const earliest = log.getByText("Looks good, start it.");
    await expect(earliest).toHaveCount(0);
    const turns = log.getByRole("article");
    await expect(turns).toHaveCount(50);

    const earlier = log.getByRole("button", { name: "Show earlier messages" });
    await earlier.click();
    await expect(earliest).toBeVisible();
    await expect(turns).toHaveCount(54);
    await expect(earlier).toHaveCount(0);
});

test("the autonomy picker in the search menu sets this search's level, and Use my default on the plan puts it back", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "drafting");
    const [summary] = await searchesOf(request, account);
    const id = must(summary).id;
    await openSearch(page, account, PAYMENTS);
    const picker = (await openSearchMenu(page)).getByLabel("Autonomy for this search");
    await expect(picker.locator("option:checked")).toHaveText(/\(your default\)$/);
    await picker.selectOption("autopilot");
    await expect(picker.locator("option:checked")).toHaveText("Autopilot");
    await closeSearchMenu(page);
    await expect(page.getByText("Autopilot: you approve only exceptions")).toBeVisible();
    await expect
        .poll(async () => (await searchOf(request, account, id)).rules.autonomy)
        .toBe("autopilot");

    await page.reload();
    const menu = await openSearchMenu(page);
    await expect(menu.getByLabel("Autonomy for this search")).toHaveValue("autopilot");
    await menu.getByRole("tablist", { name: "View" }).getByRole("tab", { name: "Plan" }).click();
    await closeSearchMenu(page);
    const autonomy = planCard(page, PAYMENTS).getByRole("region", {
        name: "Autonomy",
        exact: true,
    });
    await expect(autonomy).toContainText("Autopilot");
    await expect(autonomy).toContainText("This search");
    await autonomy.getByRole("button", { name: "Use my default" }).click();
    await expect(autonomy.getByRole("button", { name: "Use my default" })).toHaveCount(0);
    await expect
        .poll(async () => (await searchOf(request, account, id)).rules.autonomy ?? null)
        .toBeNull();
    await expect(
        (await openSearchMenu(page))
            .getByLabel("Autonomy for this search")
            .locator("option:checked"),
    ).toHaveText(/\(your default\)$/);
    await closeSearchMenu(page);
});
