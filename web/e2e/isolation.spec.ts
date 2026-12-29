import { expect, test } from "@playwright/test";

import {
    activityOf,
    newAccount,
    openAs,
    openDecisions,
    peopleIn,
    personSheet,
    sidebar,
    apiAs,
    ok,
} from "./helpers";
import { must } from "../src/test/must";

/* Two recruiters on the same stack: everything is scoped by the signed-in recruiter, so the
   second sees none of the first's searches, people, decisions or activity, and the first's ids
   read as not found. */

test("a second recruiter sees none of the first one's data, and the first's links don't open", async ({
    page,
    request,
}) => {
    const first = await newAccount(request, "outreach");
    const second = await newAccount(request, "new");
    const [search] = await ok(apiAs(request, first).GET("/api/searches"));
    const [person] = await peopleIn(request, first);
    expect(search && person).toBeTruthy();
    expect((await openDecisions(request, first)).length).toBeGreaterThan(0);

    // Through the API: empty lists, and 404 for the first recruiter's rows.
    expect(await ok(apiAs(request, second).GET("/api/searches"))).toHaveLength(0);
    expect(await peopleIn(request, second)).toHaveLength(0);
    expect(await openDecisions(request, second)).toHaveLength(0);
    expect(
        (await activityOf(request, second)).filter((e) => e.search_id === must(search).id),
    ).toHaveLength(0);
    const api = apiAs(request, second);
    expect(
        (
            await api.GET("/api/searches/{search_id}", {
                params: { path: { search_id: must(search).id } },
            })
        ).response.status,
    ).toBe(404);
    expect(
        (
            await api.GET("/api/people/{person_id}", {
                params: { path: { person_id: must(person).person_id } },
            })
        ).response.status,
    ).toBe(404);
    expect(
        (
            await api.GET("/api/activity", {
                params: { query: { candidate: must(person).candidate_id } },
            })
        ).response.status,
    ).toBe(404);
    expect(
        (
            await api.POST("/api/candidates/{candidate_id}/{action}", {
                params: { path: { candidate_id: must(person).candidate_id, action: "pause" } },
            })
        ).response.status,
    ).toBe(404);

    // Through the browser.
    await openAs(page, second, "/needs");
    await expect(page.getByText("Nothing needs you right now.")).toBeVisible();
    await expect(sidebar(page).getByRole("navigation", { name: "Searches" })).not.toContainText(
        must(search).title,
    );
    await page.goto("/people");
    await expect(
        page.getByText("No one yet. People Parley finds or you add show up here."),
    ).toBeVisible();
    await page.goto(`/searches/${must(search).id}`);
    await expect(page.getByRole("heading", { name: "Search not found" })).toBeVisible();
    await page.goto(`/people?candidate=${must(person).candidate_id}`);
    await expect(personSheet(page)).toContainText(/couldn't be found/);
});
