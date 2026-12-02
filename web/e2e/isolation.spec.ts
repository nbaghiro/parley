import { expect, test } from "@playwright/test";

import { API_URL, activityOf, newAccount, openAs, openDecisions, peopleIn, personSheet, sidebar, type SearchSummary, apiGet } from "./helpers";

/* Two recruiters on the same stack: everything is scoped by the signed-in recruiter, so the
   second sees none of the first's searches, people, decisions or activity, and the first's ids
   read as not found. */

test("a second recruiter sees none of the first one's data, and the first's links don't open", async ({ page, request }) => {
  const first = await newAccount(request, "outreach");
  const second = await newAccount(request, "new");
  const [search] = await apiGet<SearchSummary[]>(request, first, "/api/searches");
  const [person] = await peopleIn(request, first);
  expect(search && person).toBeTruthy();
  expect((await openDecisions(request, first)).length).toBeGreaterThan(0);

  // Through the API: empty lists, and 404 for the first recruiter's rows.
  expect(await apiGet<SearchSummary[]>(request, second, "/api/searches")).toHaveLength(0);
  expect(await peopleIn(request, second)).toHaveLength(0);
  expect(await openDecisions(request, second)).toHaveLength(0);
  expect((await activityOf(request, second)).filter((e) => e.search_id === search!.id)).toHaveLength(0);
  const headers = { Authorization: `Bearer ${second.token}` };
  expect((await request.get(`${API_URL}/api/searches/${search!.id}`, { headers })).status()).toBe(404);
  expect((await request.get(`${API_URL}/api/people/${person!.person_id}`, { headers })).status()).toBe(404);
  expect((await request.get(`${API_URL}/api/activity?candidate=${person!.candidate_id}`, { headers })).status()).toBe(404);
  expect((await request.post(`${API_URL}/api/candidates/${person!.candidate_id}/pause`, { headers })).status()).toBe(404);

  // Through the browser.
  await openAs(page, second, "/needs");
  await expect(page.getByText("Nothing needs you right now.")).toBeVisible();
  await expect(sidebar(page).getByRole("navigation", { name: "Searches" })).not.toContainText(search!.title);
  await page.goto("/people");
  await expect(page.getByText("No one yet. People Parley finds or you add show up here.")).toBeVisible();
  await page.goto(`/searches/${search!.id}`);
  await expect(page.getByRole("heading", { name: "Search not found" })).toBeVisible();
  await page.goto(`/people?candidate=${person!.candidate_id}`);
  await expect(personSheet(page)).toContainText(/couldn't be found/);
});
