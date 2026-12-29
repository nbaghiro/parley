import { expect, test } from "@playwright/test";

import { activityOf, newAccount, openAs, peopleIn, personSheet } from "./helpers";
import { must } from "../src/test/must";

/* People across searches, the person sheet's one timeline, and Activity, read from the outreach
   demo account (api/app/demo.py): Ines Moreau is in its running Payments search and its earlier
   Ledger search, where she was written to. */

const INES = "Ines Moreau";

test("People lists everyone across searches, filters by stage and finds by name", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "outreach");
    const everyone = await peopleIn(request, account);
    await openAs(page, account, "/people");
    await expect(page.getByRole("heading", { name: "People", level: 1 })).toBeVisible();
    const list = page.getByRole("list", { name: "People" });
    await expect(list.getByRole("listitem")).toHaveCount(everyone.length);
    const tabs = page.getByRole("tablist", { name: "Stages" });
    await expect(tabs.getByRole("tab", { name: /^Everyone/ })).toContainText(
        String(everyone.length),
    );

    const contacted = everyone.filter((r) => r.stage === "contacted");
    await tabs.getByRole("tab", { name: /^Contacted/ }).click();
    await expect(page).toHaveURL(/stage=contacted/);
    await expect(list.getByRole("listitem")).toHaveCount(contacted.length);

    await tabs.getByRole("tab", { name: /^Everyone/ }).click();
    await page.getByPlaceholder("Find by name").fill("Ines");
    await expect(list.getByRole("listitem")).toHaveCount(
        everyone.filter((r) => r.name === INES).length,
    );
    await expect(list).toContainText("Backend Engineer, Ledger");
    await expect(list).toContainText("Senior Backend Engineer, Payments");
});

test("the person sheet shows one timeline across both searches and the other search she's in", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "outreach");
    const rows = (await peopleIn(request, account)).filter((r) => r.name === INES);
    expect(rows).toHaveLength(2);
    const payments = must(rows.find((r) => r.search_title === "Senior Backend Engineer, Payments"));

    await openAs(page, account, `/people?candidate=${payments.candidate_id}`);
    const sheet = personSheet(page);
    await expect(sheet.getByRole("heading", { name: INES, level: 2 })).toBeVisible();
    const also = sheet.getByRole("region", { name: "Other searches" });
    await expect(also).toContainText("Backend Engineer, Ledger");
    await expect(also).toContainText("Contacted");

    // One timeline: what went to her in the Ledger search sits with this search's, each labelled.
    const timeline = sheet.getByRole("list", { name: "Sent, received and scheduled" });
    await expect(timeline).toContainText("Backend Engineer, Ledger");
    await expect(timeline).toContainText("Senior Backend Engineer, Payments");

    // The other search's row opens her card there.
    await also.getByRole("button", { name: "Backend Engineer, Ledger" }).click();
    const ledger = must(rows.find((r) => r.search_title === "Backend Engineer, Ledger"));
    await expect(page).toHaveURL(new RegExp(`candidate=${ledger.candidate_id}`));
    await expect(personSheet(page).getByRole("heading", { name: INES, level: 2 })).toBeVisible();

    // Escape closes the sheet and leaves People behind it.
    await page.keyboard.press("Escape");
    await expect(personSheet(page)).toHaveCount(0);
});

test("Activity lists what Parley and the recruiter did, newest first, in the recruiter's words", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "outreach");
    const entries = await activityOf(request, account);
    expect(entries.length).toBeGreaterThan(3);
    await openAs(page, account, "/activity");
    await expect(page.getByRole("heading", { name: "Activity", level: 1 })).toBeVisible();
    const main = page.getByRole("main");
    for (const e of entries.slice(0, 3)) await expect(main).toContainText(e.text);
    // Bookkeeping rows have no wording and never show.
    await expect(main).not.toContainText("run.finished");
});
