import { expect, test } from "@playwright/test";

import {
  apiGet,
  draftCard,
  messagesOf,
  openAs,
  planCard,
  readyRecruiter,
  resolve,
  sentTo,
  sourced,
  waitForDecisions,
  type Decision,
} from "./helpers";

/* Ground rules' Leave out: companies and email domains Parley never sources or contacts, across
   every search. One recruiter's search shows who the fake People Data Labs pool proposes for the
   drafting brief; a second recruiter leaves two of them out (one by company, one by email domain)
   in Ground rules before starting the same search, and neither is proposed. Then the first
   recruiter leaves out the company of someone whose intro is already drafted, and the draft says
   why it can't go. */

type PersonDetail = { id: string; name: string; profile: { company?: string }; reach: { email: string | null } };

async function detailOf(request: Parameters<typeof apiGet>[0], account: { token: string }, decision: Decision): Promise<PersonDetail> {
  return apiGet<PersonDetail>(request, account, `/api/people/${decision.person_id}`);
}

function domainOf(email: string): string {
  return email.split("@")[1]!.toLowerCase();
}

test("companies and email domains left out in Ground rules are never proposed, and a drafted intro to one can't be sent", async ({ page, request }) => {
  test.slow();
  // Who the pool proposes for this brief, with nothing left out.
  const first = await readyRecruiter(request, { autonomy: "intros", target: 20 });
  const proposed = await sourced(request, first.account, first.search.id, 3);
  const people = await Promise.all(proposed.map((d) => detailOf(request, first.account, d)));
  const byCompany = people.find((p) => p.profile.company);
  const byDomain = people.find((p) => p !== byCompany && p.reach.email && p.profile.company !== byCompany?.profile.company);
  if (!byCompany || !byDomain?.reach.email) throw new Error("the first round needs two people at different companies, one with an address");
  const company = byCompany.profile.company!;
  const domain = domainOf(byDomain.reach.email);

  // A second recruiter leaves them out in Ground rules, then starts the same search.
  const second = await readyRecruiter(request, { autonomy: "intros", target: 20 });
  await openAs(page, second.account, "/rules");
  await page.getByLabel("Companies").fill(company);
  await page.getByLabel("Email domains").fill(domain);
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." }).first()).toBeVisible();
  const rules = await apiGet<{ exclude: { companies: string[]; domains: string[] } }>(request, second.account, "/api/settings");
  expect(rules.exclude).toEqual({ companies: [company], domains: [domain] });

  await page.goto(`/searches/${second.search.id}?view=plan`);
  await planCard(page, second.search.title).getByRole("button", { name: "Start search" }).click();
  await expect(page.getByTestId("status-line")).toHaveText(/^Running/);
  const asked = await waitForDecisions(request, second.account, "person", 1, { search: second.search.id });
  const askedAbout = await Promise.all(asked.map((d) => detailOf(request, second.account, d)));
  for (const p of askedAbout) {
    expect(p.profile.company ?? "", `${p.name} works at a company left out`).not.toBe(company);
    if (p.reach.email) expect(domainOf(p.reach.email), `${p.name}'s address is on a domain left out`).not.toBe(domain);
  }
  expect(askedAbout.map((p) => p.name)).not.toContain(byCompany.name);
  expect(askedAbout.map((p) => p.name)).not.toContain(byDomain.name);

  // Back to the first recruiter: an intro drafted before the company was left out can't go.
  const target = proposed.find((d) => d.person_id === byCompany.id)!;
  await resolve(request, first.account, target.id, "approve");
  await waitForDecisions(request, first.account, "message", 1, { candidate: target.candidate_id! });
  await openAs(page, first.account, "/rules");
  await page.getByLabel("Companies").fill(company);
  await page.getByRole("button", { name: "Save changes" }).first().click();
  await expect(page.getByRole("status").filter({ hasText: "Your rules are saved." }).first()).toBeVisible();

  await page.goto("/needs?tab=drafts");
  const card = draftCard(page, target.person_name);
  await expect(card.getByTestId("draft-status")).toHaveText(`${company} is on your excluded companies.`);
  await expect(card.getByRole("button", { name: "Approve and send" })).toBeDisabled();
  await page.waitForTimeout(6_000);
  expect(await sentTo(request, first.account, target.candidate_id!)).toHaveLength(0);
  expect((await messagesOf(request, first.account, target.candidate_id!)).find((m) => m.key === "step:0")?.status).not.toBe("sent");
});
