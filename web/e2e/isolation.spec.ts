import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

import {
    expect,
    test,
    activityOf,
    newAccount,
    openAs,
    openDecisions,
    peopleIn,
    personSheet,
    sidebar,
    apiAs,
    ok,
    stringIn,
} from "./helpers";
import { must } from "../src/test/helpers";

const API_URL = process.env.E2E_API_URL ?? "http://localhost:8033";
const PDF_FIXTURE = fileURLToPath(new URL("./fixtures/job-description.pdf", import.meta.url));

/* Two recruiters on the same stack: everything is scoped by the signed-in recruiter, so the
   second sees none of the first's searches, people, decisions, files or activity, the first's
   ids read as not found, and pressing the first's cards (the requests their buttons send)
   finds nothing and changes nothing. */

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
    // A file the first recruiter attached, through the route the composer uploads to.
    const uploaded = await request.post(`${API_URL}/api/files`, {
        headers: { Authorization: `Bearer ${first.token}` },
        multipart: {
            file: {
                name: "job-description.pdf",
                mimeType: "application/pdf",
                buffer: await readFile(PDF_FIXTURE),
            },
        },
    });
    expect(uploaded.status()).toBe(201);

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
            await api.GET("/api/people/{person_id}/timeline", {
                params: { path: { person_id: must(person).person_id } },
            })
        ).response.status,
    ).toBe(404);

    // The first recruiter's cards, read and pressed as the page would: not found, and unchanged.
    const before = await ok(
        apiAs(request, first).GET("/api/searches/{search_id}", {
            params: { path: { search_id: must(search).id } },
        }),
    );
    const [decision] = await openDecisions(request, first);
    const planKey = `plan:search:${must(search).id}`;
    const fileKey = `file:file:${stringIn(await uploaded.json(), "key")}`;
    const cards = await ok(
        api.GET("/api/cards", {
            params: { query: { ref: [planKey, must(decision).card_key, fileKey] } },
        }),
    );
    expect(cards.map((c) => c.type)).toEqual(["unavailable", "unavailable", "unavailable"]);
    const presses: [string, string][] = [
        ["start", planKey],
        ["approve", must(decision).card_key],
        ["open", fileKey],
    ];
    for (const [verb, ref] of presses) {
        const pressed = await api.POST("/api/act", { body: { verb, ref, args: {} } });
        expect(pressed.response.status, `${verb} on ${ref}`).toBe(404);
    }
    expect(
        (
            await api.POST("/api/decisions/resolve", {
                body: { decision_ids: [must(decision).id], answer: "approve" },
            })
        ).response.status,
    ).toBe(404);
    expect(
        (
            await api.PATCH("/api/searches/{search_id}", {
                params: { path: { search_id: must(search).id } },
                body: { rules: { autonomy: "autopilot" } },
            })
        ).response.status,
    ).toBe(404);
    expect(
        (
            await api.POST("/api/searches/{search_id}/pause", {
                params: { path: { search_id: must(search).id } },
            })
        ).response.status,
    ).toBe(404);
    expect((await openDecisions(request, first)).map((d) => d.id)).toContain(must(decision).id);
    const still = await ok(
        apiAs(request, first).GET("/api/searches/{search_id}", {
            params: { path: { search_id: must(search).id } },
        }),
    );
    expect(still.status).toBe(before.status);
    expect(still.rules).toEqual(before.rules);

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
