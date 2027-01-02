import type { Page } from "@playwright/test";

import {
    expect,
    test,
    parleyTurns,
    candidateRow,
    deliver,
    draftCard,
    JOB_DESCRIPTION,
    JOB_TITLE,
    planCard,
    newAccount,
    openAs,
    openDecisions,
    replied,
    personCard,
    personSheet,
    searchesOf,
    send,
    sentTo,
    sidebar,
    turnOnPeopleSearch,
    waitForCandidate,
    waitForDecisions,
    waitForSent,
    expectStatus,
} from "./helpers";
import { must } from "../src/test/helpers";

/* One recruiter's first search on the fake tier, each step built on the one before it and driven
   through the page, moving between screens from the sidebar: a new account connects Gmail and
   turns off quiet hours, pastes a job description, lowers the fit line on the plan Parley drafts
   and starts it, reads the people the first round proposes with their scores and reasons,
   approves one, finds the intro can't go until the email footer has a postal address (the
   CAN-SPAM and CASL gate in api/app/checks.py), adds it in Settings, approves the intro, and
   hands the conversation over once the person says they're interested.

   The only steps taken through the API are the ones a recruiter can't take: switching the fake
   People Data Labs on (Parley's key, not the recruiter's) and the person's reply arriving in
   the fake Gmail. The other specs start from a seeded state; this one proves the steps join up.
   The live journey (e2e/live/journey.spec.ts) does the same against the real model and PDL. */

const ADDRESS = "350 Bay St, Toronto ON";

async function needsTab(page: Page, label: string): Promise<void> {
    await page
        .getByRole("tablist", { name: "Kinds" })
        .getByRole("tab", { name: new RegExp(`^${label}`) })
        .click();
}

test("a new recruiter goes from a pasted description to a sent intro and a hand-off", async ({
    page,
    request,
}) => {
    test.slow();
    const account = await newAccount(request, "new");
    await turnOnPeopleSearch(request, account);

    // Gmail, from Settings.
    await openAs(page, account);
    await sidebar(page).getByRole("link", { name: "Settings" }).click();
    const gmail = page.getByRole("region", { name: "Gmail" });
    await gmail.getByRole("button", { name: "Connect Gmail" }).click();
    await expect(
        page.getByRole("region", { name: "Gmail" }).getByTestId("gmail-status"),
    ).toHaveText(/^Connected/, { timeout: 15_000 });

    // No quiet hours, so the intro goes whatever the time of day the suite runs.
    await sidebar(page).getByRole("link", { name: "Ground rules" }).click();
    await page.getByLabel("Don't send between").fill("00:00");
    await page.getByLabel("and", { exact: true }).fill("00:00");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }),
    ).toBeVisible();
    await expect(page.getByTestId("quiet-now")).toContainText("It isn't quiet hours now.");

    // The description becomes a plan, and Start runs the first sourcing round.
    await sidebar(page).getByRole("link", { name: "New search" }).click();
    await send(page, JOB_DESCRIPTION, "Job description");
    await expect(page).toHaveURL(/\/searches\/[^/?]+$/);
    const plan = planCard(page, JOB_TITLE).first();
    await expect(plan).toBeVisible({ timeout: 20_000 });
    await replied(page);
    // The pool FakeLLM scores has few data engineers near 80, so the recruiter lowers the line.
    const line = plan.getByRole("region", { name: "Fit line", exact: true });
    await line.getByRole("button", { name: "Edit fit line" }).click();
    await line.getByLabel("Propose people scoring at or above").fill("50");
    await line.getByRole("button", { name: "Save" }).click();
    await expect(line).toContainText("50");
    await plan.getByRole("button", { name: "Start search" }).click();
    await expectStatus(page, /^Running/);
    const [search] = await searchesOf(request, account);
    expect(must(search).title).toBe(JOB_TITLE);

    // The round posts in the search's thread: the people above the line, each with a score and
    // the reason for it.
    const proposed = await waitForDecisions(request, account, "person", 1, {
        search: must(search).id,
    });
    const name = must(proposed[0]).person_name;
    const candidate = must(must(proposed[0]).candidate_id);
    const update = parleyTurns(page, "update")
        .filter({ hasText: /above your line and waiting for you/ })
        .first();
    await expect(update).toBeVisible({ timeout: 20_000 });
    const fit = (await candidateRow(request, account, must(search).id, candidate)).fit;
    const item = update
        .getByRole("list", { name: /proposed (person|people), list$/ })
        .getByRole("listitem", { name: `${name}, fit ${String(fit)}` });
    await expect(item).toBeVisible();
    // FakeLLM's reason reads the profile against the rubric ("Lists SQL as a skill.").
    await expect(item).toContainText(/as a skill|evidence/);

    // Approved from Needs you, which starts their sequence; the intro is drafted.
    await sidebar(page)
        .getByRole("link", { name: /^Needs you/ })
        .click();
    await needsTab(page, "People");
    await personCard(page, name).getByRole("button", { name: "Approve", exact: true }).click();
    await expect(personCard(page, name).getByRole("status")).toHaveText(`Approved ${name}.`);
    await waitForDecisions(request, account, "message", 1, { candidate });

    // The footer has no postal address yet, so the intro can't be approved, and says where to add it.
    await needsTab(page, "Messages");
    const intro = draftCard(page, name);
    await expect(intro).toContainText(`Intro email to ${name}`);
    await expect(intro.getByTestId("draft-status")).toHaveText(
        "Add your postal address to the email footer in Settings. Every email needs one.",
    );
    await expect(intro.getByRole("button", { name: "Approve and send" })).toBeDisabled();

    await sidebar(page).getByRole("link", { name: "Settings" }).click();
    await page.getByLabel("Postal address").fill(ADDRESS);
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your settings are saved." }),
    ).toBeVisible();

    // Now it can go, with the address and an unsubscribe link in its footer.
    await sidebar(page)
        .getByRole("link", { name: /^Needs you/ })
        .click();
    await needsTab(page, "Messages");
    await expect(intro.getByTestId("draft-status")).toHaveText("Waiting for your approval");
    await intro.getByRole("button", { name: "Approve and send" }).click();
    const [email] = await waitForSent(request, account, candidate);
    expect(must(email).text).toContain(ADDRESS);
    expect(must(email).text).toContain(must(email).unsubscribe_url);
    // The fake Gmail lists the email a moment before the send is recorded as done.
    await waitForCandidate(
        request,
        account,
        must(search).id,
        candidate,
        (r) => r.stage === "contacted",
        30_000,
        "stage contacted",
    );

    // They're interested: the conversation is handed to the recruiter, who marks it handled.
    await deliver(
        request,
        account,
        candidate,
        "Sounds good, I'd be happy to talk. I'm interested.",
    );
    await waitForDecisions(request, account, "handoff", 1, { candidate });
    await sidebar(page)
        .getByRole("link", { name: /^Needs you/ })
        .click();
    await needsTab(page, "Handed to you");
    const handoff = personCard(page, name);
    await expect(handoff).toContainText("Handed to you");
    await handoff.getByRole("button", { name: "Mark handled" }).click();
    await expect(handoff.getByRole("status")).toHaveText(
        `Marked handled. ${name} is off Needs you.`,
    );
    await expect
        .poll(async () => (await candidateRow(request, account, must(search).id, candidate)).stage)
        .toBe("handed_off");

    // The person sheet has the whole conversation, and nothing more goes to them.
    await sidebar(page).getByRole("link", { name: "People", exact: true }).click();
    await page
        .getByRole("list", { name: "People" })
        .getByRole("button", { name: new RegExp(`^${name}`) })
        .click();
    await expect(page).toHaveURL(new RegExp(`candidate=${candidate}`));
    const timeline = personSheet(page).getByRole("list", { name: "Sent, received and scheduled" });
    await timeline.getByRole("button", { name: /Replied/ }).click();
    await expect(timeline).toContainText("happy to talk");
    expect(await sentTo(request, account, candidate)).toHaveLength(1);
    expect(
        (await openDecisions(request, account)).filter((d) => d.candidate_id === candidate),
    ).toHaveLength(0);
});
