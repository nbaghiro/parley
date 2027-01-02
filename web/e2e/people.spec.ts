import {
    expect,
    test,
    activityOf,
    apiAs,
    newAccount,
    ok,
    openAs,
    peopleIn,
    personSheet,
    searchesOf,
    send,
    sidebar,
    succeeds,
    thread,
} from "./helpers";
import { must } from "../src/test/helpers";

/* People across searches, the person sheet's one timeline, and Activity, read from the outreach
   demo account (api/app/demo.py): Ines Moreau is in its running Payments search and its earlier
   Ledger search, where she was written to. The recruiter gets to each screen from the sidebar and
   opens a person by clicking their row; one test opens the sheet from a shared link. */

const INES = "Ines Moreau";
const PAYMENTS = "Senior Backend Engineer, Payments";

test("People lists everyone across searches, filters by stage and finds by name", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "outreach");
    const everyone = await peopleIn(request, account);
    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: "People", exact: true }).click();
    await expect(page.getByRole("heading", { name: "People", level: 1 })).toBeVisible();
    const list = page.getByRole("list", { name: "People" });
    await expect(list.getByRole("listitem")).toHaveCount(everyone.length);
    const tabs = page.getByRole("tablist", { name: "Stages" });
    await expect(tabs.getByRole("tab", { name: /^Everyone/ })).toContainText(
        String(everyone.length),
    );

    // Contacted is everyone Parley has emailed, as on Today (handover.spec.ts has someone who
    // replied since).
    const contacted = await peopleIn(request, account, undefined, "contacted");
    await tabs.getByRole("tab", { name: /^Contacted/ }).click();
    await expect(page).toHaveURL(/stage=contacted/);
    await expect(tabs.getByRole("tab", { selected: true })).toContainText(String(contacted.length));
    await expect(list.getByRole("listitem")).toHaveCount(contacted.length);

    await tabs.getByRole("tab", { name: /^Everyone/ }).click();
    await page.getByPlaceholder("Find by name").fill("Ines");
    await expect(list.getByRole("listitem")).toHaveCount(
        everyone.filter((r) => r.name === INES).length,
    );
    await expect(list).toContainText("Backend Engineer, Ledger");
    await expect(list).toContainText(PAYMENTS);
});

test("clicking a person opens one timeline across both searches and the other search she's in", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "outreach");
    const rows = (await peopleIn(request, account)).filter((r) => r.name === INES);
    expect(rows).toHaveLength(2);
    const payments = must(rows.find((r) => r.search_title === PAYMENTS));

    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: "People", exact: true }).click();
    await page
        .getByRole("list", { name: "People" })
        .getByRole("listitem")
        .filter({ hasText: INES })
        .filter({ hasText: PAYMENTS })
        .getByRole("button")
        .click();
    await expect(page).toHaveURL(new RegExp(`candidate=${payments.candidate_id}`));
    const sheet = personSheet(page);
    await expect(sheet.getByRole("heading", { name: INES, level: 2 })).toBeVisible();
    const also = sheet.getByRole("region", { name: "Other searches" });
    await expect(also).toContainText("Backend Engineer, Ledger");
    await expect(also).toContainText("Contacted");

    // One timeline: what went to her in the Ledger search sits with this search's, each labelled.
    const timeline = sheet.getByRole("list", { name: "Sent, received and scheduled" });
    await expect(timeline).toContainText("Backend Engineer, Ledger");
    await expect(timeline).toContainText(PAYMENTS);

    // The other search's row opens her card there.
    await also.getByRole("button", { name: "Backend Engineer, Ledger" }).click();
    const ledger = must(rows.find((r) => r.search_title === "Backend Engineer, Ledger"));
    await expect(page).toHaveURL(new RegExp(`candidate=${ledger.candidate_id}`));
    await expect(personSheet(page).getByRole("heading", { name: INES, level: 2 })).toBeVisible();

    // Escape closes the sheet and leaves People behind it.
    await page.keyboard.press("Escape");
    await expect(personSheet(page)).toHaveCount(0);
    await expect(page).not.toHaveURL(/candidate=/);
    await expect(page.getByRole("heading", { name: "People", level: 1 })).toBeVisible();
});

test("a shared link to a person opens their sheet over the page, and Close leaves the page", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "outreach");
    const ines = must(
        (await peopleIn(request, account)).find(
            (r) => r.name === INES && r.search_title === PAYMENTS,
        ),
    );
    await openAs(page, account, `/activity?candidate=${ines.candidate_id}`);
    const sheet = personSheet(page);
    await expect(sheet.getByRole("heading", { name: INES, level: 2 })).toBeVisible();
    await sheet.getByRole("button", { name: "Close the sheet" }).click();
    await expect(sheet).toHaveCount(0);
    await expect(page).toHaveURL(/\/activity$/);
    await expect(page.getByRole("heading", { name: "Activity", level: 1 })).toBeVisible();
});

test("closing the person sheet with Escape, Close or Back puts focus back on the row that opened it", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "outreach");
    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: "People", exact: true }).click();
    const row = page
        .getByRole("list", { name: "People" })
        .getByRole("listitem")
        .filter({ hasText: INES })
        .filter({ hasText: PAYMENTS })
        .getByRole("button");
    const sheet = personSheet(page);

    await row.focus();
    await page.keyboard.press("Enter");
    await expect(sheet.getByRole("heading", { name: INES, level: 2 })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(sheet).toHaveCount(0);
    await expect(row).toBeFocused();

    await page.keyboard.press("Enter");
    await expect(sheet.getByRole("heading", { name: INES, level: 2 })).toBeVisible();
    await sheet.getByRole("button", { name: "Close the sheet" }).click();
    await expect(sheet).toHaveCount(0);
    await expect(row).toBeFocused();

    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/candidate=/);
    await expect(sheet.getByRole("heading", { name: INES, level: 2 })).toBeVisible();
    await page.goBack();
    await expect(sheet).toHaveCount(0);
    await expect(page).not.toHaveURL(/candidate=/);
    await expect(row).toBeFocused();
    // Forward opens the sheet again, the way the link left it.
    await page.goForward();
    await expect(sheet.getByRole("heading", { name: INES, level: 2 })).toBeVisible();
});

test("a person's row says whether they wait for your approval or sit below the fit line", async ({
    page,
    request,
}) => {
    // In the active account's Payments search (fit line 80), Maya Okafor (92) is proposed and
    // Leah Park (64) is below the line; neither has a next step yet.
    const account = await newAccount(request, "active");
    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: "People", exact: true }).click();
    const rows = page.getByRole("list", { name: "People" }).getByRole("listitem");
    const maya = rows.filter({ hasText: "Maya Okafor" });
    const leah = rows.filter({ hasText: "Leah Park" });
    await expect(maya).toContainText("Waiting for your approval");
    await expect(leah).toContainText("Below the fit line");

    // The sheet says the same as the row.
    await leah.getByRole("button").click();
    await expect(personSheet(page)).toContainText("Below the fit line");
});

const FIRST = ["Avery", "Blake", "Casey", "Devon", "Emery", "Finley", "Harper", "Jordan"];
const LAST = ["Abara", "Brennan", "Castillo", "Dubois", "Eriksen", "Fontaine", "Gallagher"];

test("People shows the newest fifty, and Show more brings in the rest", async ({
    page,
    request,
}) => {
    test.slow();
    // 55 people come in through a CSV export dropped in the started search's composer.
    const account = await newAccount(request, "started");
    const people = FIRST.flatMap((first) => LAST.map((last) => [first, last] as const)).slice(
        0,
        55,
    );
    const csv = [
        "First Name,Last Name,Headline,Location,Current Title,Current Company,Email Address,Profile URL",
        ...people.map(
            ([first, last], i) =>
                `${first},${last},Senior Data Engineer,"Toronto, Ontario, Canada",Senior Data Engineer,Northpeak,,https://www.linkedin.com/in/${first.toLowerCase()}-${last.toLowerCase()}-${String(i)}-e2e`,
        ),
    ].join("\n");
    await openAs(page, account);
    await sidebar(page).getByRole("navigation", { name: "Searches" }).getByRole("link").click();
    await expect(thread(page)).toBeVisible();
    await page.getByTestId("attach-input").setInputFiles({
        name: "recruiter-export.csv",
        mimeType: "text/csv",
        buffer: Buffer.from(csv),
    });
    await send(page, "Add everyone in this export.");
    await expect(page.getByRole("region", { name: "55 new people", exact: true })).toBeVisible({
        timeout: 60_000,
    });
    const everyone = await peopleIn(request, account);
    expect(everyone).toHaveLength(55);

    await sidebar(page).getByRole("link", { name: "People", exact: true }).click();
    const list = page.getByRole("list", { name: "People" });
    await expect(list.getByRole("listitem")).toHaveCount(50);
    await expect(
        page.getByRole("tablist", { name: "Stages" }).getByRole("tab", { name: /^Everyone/ }),
    ).toContainText("55");
    const more = page.getByRole("button", { name: "Show more" });
    await more.click();
    await expect(list.getByRole("listitem")).toHaveCount(55);
    await expect(more).toHaveCount(0);
    for (const row of everyone) await expect(list).toContainText(row.name);
});

test("Activity lists what Parley and the recruiter did, newest first, in the recruiter's words", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "outreach");
    const entries = await activityOf(request, account);
    expect(entries.length).toBeGreaterThan(3);
    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: "Activity", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Activity", level: 1 })).toBeVisible();
    const main = page.getByRole("main");
    for (const e of entries.slice(0, 3)) await expect(main).toContainText(e.text);
    // Bookkeeping rows have no wording and never show.
    await expect(main).not.toContainText("run.finished");

    // A row about a person opens their sheet.
    const about = must(entries.find((e) => e.candidate_id));
    const person = must(
        (await peopleIn(request, account)).find((r) => r.candidate_id === about.candidate_id),
    );
    await main.getByRole("button", { name: about.text, exact: true }).first().click();
    await expect(page).toHaveURL(new RegExp(`candidate=${must(about.candidate_id)}`));
    await expect(
        personSheet(page).getByRole("heading", { name: person.name, level: 2 }),
    ).toBeVisible();
});

test("Activity shows the newest fifty, and Show older brings in the rest", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "outreach");
    // Pausing and resuming the running search through the routes its menu uses adds two rows a time.
    const api = apiAs(request, account);
    const running = must((await searchesOf(request, account)).find((s) => s.status === "running"));
    const path = { params: { path: { search_id: running.id } } };
    for (let i = 0; i < 30; i++) {
        await succeeds(api.POST("/api/searches/{search_id}/pause", path));
        await succeeds(api.POST("/api/searches/{search_id}/resume", path));
    }
    const all = (await ok(api.GET("/api/activity", { params: { query: { limit: 200 } } }))).entries;
    expect(all.length).toBeGreaterThan(60);
    expect(all.length).toBeLessThanOrEqual(100);

    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: "Activity", exact: true }).click();
    const rows = page.getByRole("main").locator("li:has(time)");
    await expect(rows).toHaveCount(50);
    const older = page.getByRole("button", { name: "Show older" });
    await older.click();
    await expect(rows).toHaveCount(all.length);
    await expect(older).toHaveCount(0);
    await expect(page.getByRole("main")).toContainText(must(all.at(-1)).text);
});
