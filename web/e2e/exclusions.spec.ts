import { fileURLToPath } from "node:url";

import type { APIRequestContext } from "@playwright/test";

import {
    expect,
    test,
    apiAs,
    ok,
    type Decision,
    draftCard,
    planCard,
    messagesOf,
    openAs,
    readyRecruiter,
    resolve,
    sentTo,
    sourced,
    waitForDecisions,
    expectStatus,
    waitForCandidate,
    eventually,
    finished,
    holds,
    openDecisions,
    newAccount,
    peopleIn,
    send,
    type PersonDetail,
} from "./helpers";
import { must } from "../src/test/must";

/* Ground rules' Leave out: companies and email domains Parley never sources or contacts, across
   every search. One recruiter's search shows who the fake People Data Labs pool proposes for the
   drafting brief; a second recruiter leaves two of them out (one by company, one by email domain)
   in Ground rules before starting the same search, and neither is proposed. Then the first
   recruiter leaves out the company of someone whose intro is already drafted, and the intro is
   cancelled with nothing left waiting on them. Removing an exclusion puts the people it stopped on
   one card in Needs you, and Resume starts their sequence again under the search's rules. */

async function detailOf(
    request: APIRequestContext,
    account: { token: string },
    decision: Decision,
): Promise<PersonDetail> {
    return ok(
        apiAs(request, account).GET("/api/people/{person_id}", {
            params: { path: { person_id: must(decision.person_id) } },
        }),
    );
}

function domainOf(email: string): string {
    return must(email.split("@")[1]).toLowerCase();
}

test("companies and email domains left out in Ground rules are never proposed, and a drafted intro to one can't be sent", async ({
    page,
    request,
}) => {
    test.slow();
    // Who the pool proposes for this brief, with nothing left out.
    const first = await readyRecruiter(request, { autonomy: "intros", target: 20 });
    const proposed = await sourced(request, first.account, first.search.id, 3);
    const people = await Promise.all(proposed.map((d) => detailOf(request, first.account, d)));
    const byCompany = people.find((p) => p.profile.company);
    const byDomain = people.find(
        (p) => p !== byCompany && p.reach.email && p.profile.company !== byCompany?.profile.company,
    );
    if (!byCompany || !byDomain?.reach.email)
        throw new Error(
            "the first round needs two people at different companies, one with an address",
        );
    const company = byCompany.profile.company;
    const domain = domainOf(byDomain.reach.email);

    // A second recruiter leaves them out in Ground rules, then starts the same search.
    const second = await readyRecruiter(request, { autonomy: "intros", target: 20 });
    await openAs(page, second.account, "/rules");
    await page.getByLabel("Companies").fill(company);
    await page.getByLabel("Email domains").fill(domain);
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }).first(),
    ).toBeVisible();
    const rules = await ok(apiAs(request, second.account).GET("/api/settings"));
    expect(rules.exclude).toEqual({ companies: [company], domains: [domain] });

    await page.goto(`/searches/${second.search.id}?view=plan`);
    await planCard(page, second.search.title).getByRole("button", { name: "Start search" }).click();
    await expectStatus(page, /^Running/);
    const asked = await waitForDecisions(request, second.account, "person", 1, {
        search: second.search.id,
    });
    const askedAbout = await Promise.all(asked.map((d) => detailOf(request, second.account, d)));
    for (const p of askedAbout) {
        expect(p.profile.company, `${p.name} works at a company left out`).not.toBe(company);
        if (p.reach.email)
            expect(domainOf(p.reach.email), `${p.name}'s address is on a domain left out`).not.toBe(
                domain,
            );
    }
    expect(askedAbout.map((p) => p.name)).not.toContain(byCompany.name);
    expect(askedAbout.map((p) => p.name)).not.toContain(byDomain.name);

    // Back to the first recruiter: an intro drafted before the company was left out can't go.
    const target = must(proposed.find((d) => d.person_id === byCompany.id));
    await resolve(request, first.account, target.id, "approve");
    await waitForDecisions(request, first.account, "message", 1, {
        candidate: must(target.candidate_id),
    });
    await openAs(page, first.account, "/rules");
    await page.getByLabel("Companies").fill(company);
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }).first(),
    ).toBeVisible();

    // Leaving the company out withdraws the intro's decision and cancels it: nothing waits on the recruiter.
    const candidateId = must(target.candidate_id);
    await eventually(
        () => messagesOf(request, first.account, candidateId),
        (rows) => rows.find((m) => m.key === "step:0")?.status === "cancelled",
        30_000,
        "the intro cancelled",
    );
    expect(
        (await openDecisions(request, first.account)).filter((d) => d.candidate_id === candidateId),
    ).toHaveLength(0);
    await page.goto("/needs?tab=drafts");
    await expect(draftCard(page, target.person_name)).toHaveCount(0);
    await waitForCandidate(
        request,
        first.account,
        first.search.id,
        candidateId,
        finished,
        30_000,
        "the sequence stopped",
    );
    expect(await sentTo(request, first.account, candidateId)).toHaveLength(0);
});

test("lifting an exclusion offers the people it stopped back, and Resume drafts their intro again", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros", target: 20 });
    const proposed = await sourced(request, account, search.id, 1);
    const people = await Promise.all(
        proposed.map(async (d) => ({ decision: d, person: await detailOf(request, account, d) })),
    );
    const chosen = people.find((p) => p.person.profile.company);
    if (!chosen) throw new Error("the first round needs someone with a company");
    const company = chosen.person.profile.company;
    const candidateId = must(chosen.decision.candidate_id);
    const name = chosen.decision.person_name;
    await resolve(request, account, chosen.decision.id, "approve");
    const [first] = await waitForDecisions(request, account, "message", 1, {
        candidate: candidateId,
    });

    // Leaving the company out cancels the intro and ends the sequence.
    await openAs(page, account, "/rules");
    await page.getByLabel("Companies").fill(company);
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }).first(),
    ).toBeVisible();
    await eventually(
        () => messagesOf(request, account, candidateId),
        (rows) => rows.find((m) => m.key === "step:0")?.status === "cancelled",
        30_000,
        "the intro cancelled",
    );
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        finished,
        30_000,
        "the sequence stopped",
    );

    // Removing it again puts one card in Needs you listing them.
    await page.getByLabel("Companies").fill("");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }).first(),
    ).toBeVisible();
    await page.goto("/needs?tab=proposals");
    const card = page.getByRole("region", { name: "People an exclusion had stopped" });
    await expect(card).toHaveCount(1);
    await expect(card).toContainText(name);
    await card.getByRole("button", { name: "Resume" }).click();
    await expect(card).toContainText("Picked up again.");

    // The sequence starts again: the intro is drafted and waits for approval, as Approve intros says.
    const [again] = await waitForDecisions(request, account, "message", 1, {
        candidate: candidateId,
    });
    expect(must(again).id).not.toBe(must(first).id);
    expect(
        (await messagesOf(request, account, candidateId)).find((m) => m.key === "step:0")?.status,
    ).toBe("draft");
    expect(await sentTo(request, account, candidateId)).toHaveLength(0);
});

test("Dismiss on the card of people an exclusion had stopped leaves them as they are", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros", target: 20 });
    const proposed = await sourced(request, account, search.id, 1);
    const people = await Promise.all(
        proposed.map(async (d) => ({ decision: d, person: await detailOf(request, account, d) })),
    );
    const chosen = people.find((p) => p.person.profile.company);
    if (!chosen) throw new Error("the first round needs someone with a company");
    const candidateId = must(chosen.decision.candidate_id);
    await resolve(request, account, chosen.decision.id, "approve");
    await waitForDecisions(request, account, "message", 1, { candidate: candidateId });

    await openAs(page, account, "/rules");
    const companies = page.getByLabel("Companies");
    const save = async () => {
        await page.getByRole("button", { name: "Save changes" }).first().click();
        await expect(
            page.getByRole("status").filter({ hasText: "Your rules are saved." }).first(),
        ).toBeVisible();
    };
    await companies.fill(chosen.person.profile.company);
    await save();
    await waitForCandidate(
        request,
        account,
        search.id,
        candidateId,
        finished,
        30_000,
        "the sequence stopped",
    );
    await companies.fill("");
    await save();

    await page.goto("/needs?tab=proposals");
    const card = page.getByRole("region", { name: "People an exclusion had stopped" });
    await expect(card).toContainText(chosen.decision.person_name);
    await card.getByRole("button", { name: "Dismiss" }).click();
    await expect(card).toContainText("Left as they are.");
    await expect(card.getByRole("button", { name: "Resume" })).toHaveCount(0);
    expect(await openDecisions(request, account, { kind: "resume" })).toHaveLength(0);

    // Nothing is drafted for them again, and nothing goes.
    await holds(
        () => openDecisions(request, account, { kind: "message" }),
        (open) => open.every((d) => d.candidate_id !== candidateId),
        Date.now() + 6_000,
        "no new draft for them",
    );
    expect(
        (await messagesOf(request, account, candidateId)).find((m) => m.key === "step:0")?.status,
    ).toBe("cancelled");
    expect(await sentTo(request, account, candidateId)).toHaveLength(0);
    await page.reload();
    await expect(card).toHaveCount(0);
});

test("an imported person at a left-out company says so on the people card and isn't approved with the rest", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "started");
    const [search] = await ok(apiAs(request, account).GET("/api/searches"));
    await openAs(page, account, "/rules");
    await page.getByLabel("Companies").fill("Quayside");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }).first(),
    ).toBeVisible();

    await page.goto(`/searches/${must(search).id}`);
    await page
        .getByTestId("attach-input")
        .setInputFiles(fileURLToPath(new URL("./fixtures/sales-navigator.csv", import.meta.url)));
    await expect(page.getByRole("list", { name: "Attached files" })).toContainText(
        "sales-navigator.csv",
    );
    await send(page, "Here's my Sales Navigator lead list.");
    await expect(page.getByRole("region", { name: "3 new people", exact: true })).toBeVisible({
        timeout: 15_000,
    });
    // Approving retitles the card, so it's found by its kind from here.
    const card = page.locator('[data-card="people"]').last();
    const yara = card
        .locator("li[data-row]")
        .filter({ has: page.getByRole("button", { name: "Yara Silva", exact: true }) });
    await expect(yara).toContainText(
        "Quayside is on your excluded companies, so Parley won't contact them.",
    );

    await card.getByRole("button", { name: "Select all" }).click();
    await expect(card).toContainText("3 selected · 2 can be approved");
    await card.getByRole("button", { name: "Approve selected" }).click();
    await expect(card.getByRole("status")).toHaveText("Approved 2 people.");
    const stages = async () =>
        Object.fromEntries(
            (await peopleIn(request, account, must(search).id)).map((r) => [r.name, r.stage]),
        );
    await expect
        .poll(stages)
        .toEqual({ "Amira Haddad": "approved", "Lukas Brandt": "approved", "Yara Silva": "new" });
});
