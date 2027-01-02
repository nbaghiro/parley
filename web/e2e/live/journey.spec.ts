import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import {
    activityOf,
    deliver,
    draftCard,
    messagesOf,
    newAccount,
    openAs,
    openDecisions,
    outboxOf,
    peopleIn,
    type PeopleRow,
    personSheet,
    runDay,
    searchesOf,
    searchOf,
    type SeededAccount,
    send,
    sentTo,
    turnsOf,
    eventually,
    waitForDecisions,
    waitForSent,
    expectStatus,
    firstName,
} from "../helpers";
import { must } from "../../src/test/helpers";

/* One new recruiter's first search, end to end, on the real model and the real People Data Labs
   (`make e2e-live`). Gmail, Findymail and MillionVerifier are the in-process fakes. On a paid or
   trial PDL key the people found have their real addresses, so what keeps them from being
   emailed is the fake Gmail: every email lands in its mailbox and goes nowhere else.

   The steps share one account and one search and run in order, so a run spends one sourcing
   round. The model's wording changes from run to run, so the checks are on what it did (the
   plan's fields, the rules it set, the cards and decisions it made), not on its sentences. */

test.describe.configure({ mode: "serial" });

// The most PDL credits the search may spend: one round of at most this many people.
const CREDITS = 10;
const LONG = { timeout: 240_000 };

const JOB_DESCRIPTION = `Senior Backend Engineer, Payments
Northwind Ledger, Toronto (hybrid, three days a week in the office)

Northwind Ledger builds payment infrastructure for Canadian marketplaces. We're hiring a senior
backend engineer to join the payouts team.

What you'll do
- Design and run the services that move money between marketplaces and their sellers
- Own reliability for the ledger: idempotency, reconciliation and incident response
- Work with product on new payout methods

What we're looking for
- 6+ years building backend services in production
- Go or Python
- PostgreSQL at scale
- Experience with payments, billing or other financial systems

Nice to have
- Kubernetes
- Experience at a fintech

Salary: $170k to $200k CAD plus equity.`;

let account: SeededAccount;
let searchId: string;
let chosen: PeopleRow;

/** Waits for Parley to finish a real model turn: the composer takes files again. */
async function answered(page: Page): Promise<void> {
    await expect(page.getByRole("button", { name: "Attach a file" })).toBeEnabled(LONG);
}

async function brief(request: APIRequestContext) {
    return (await searchOf(request, account, searchId)).brief;
}

test("a new recruiter connects Gmail, sets the email footer and turns off quiet hours", async ({
    page,
    request,
}) => {
    account = await newAccount(request, "new");
    await openAs(page, account, "/settings");
    const gmail = page.getByRole("region", { name: "Gmail" });
    await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
    await gmail.getByRole("button", { name: "Connect Gmail" }).click();
    await expect(page).toHaveURL(/\/settings$/, { timeout: 15_000 });
    await expect(
        page.getByRole("region", { name: "Gmail" }).getByTestId("gmail-status"),
    ).toHaveText(/^Connected/);
    // Settings asks for no provider keys: people search runs on Parley's own.
    await expect(page.getByText(/API key/)).toHaveCount(0);

    // Every email carries a postal address in its footer; without one, drafts wait.
    await page.getByLabel("Postal address").fill("100 King St W, Toronto ON");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your settings are saved." }),
    ).toBeVisible();

    // No quiet hours, so the intro goes whatever the time of day the suite runs. With the default
    // 19:00 to 08:00 (Toronto), an evening run held the send until morning and the send step timed out.
    await page.goto("/rules");
    await page.getByLabel("Don't send between").fill("00:00");
    await page.getByLabel("and", { exact: true }).fill("00:00");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }),
    ).toBeVisible();
    await expect(page.getByTestId("quiet-now")).toContainText("It isn't quiet hours now.");
});

test("a pasted job description becomes a plan", async ({ page, request }) => {
    await openAs(page, account, "/new");
    await expect(page.getByRole("heading", { name: "New search", level: 1 })).toBeVisible();
    await send(page, JOB_DESCRIPTION, "Job description");
    await expect(page).toHaveURL(/\/searches\/[^/?]+$/, { timeout: 30_000 });
    searchId = must(new URL(page.url()).pathname.split("/").pop());

    const card = page.locator('[data-card="plan"]').first();
    await expect(card).toBeVisible(LONG);
    await answered(page);
    await expectStatus(page, /^Draft/);

    const plan = await brief(request);
    expect(plan.role.value.title.toLowerCase()).toContain("backend");
    expect(plan.role.value.location).toMatch(/toronto/i);
    expect(plan.rubric.value.length).toBeGreaterThanOrEqual(3);
    await expect(card.getByRole("region", { name: "Role", exact: true })).toContainText(/Toronto/i);
});

test("the plan changes from chat", async ({ page, request }) => {
    await openAs(page, account, `/searches/${searchId}`);
    await send(page, "Set the fit line to 55.");
    await answered(page);
    await expect.poll(async () => (await brief(request)).line.value, LONG).toBe(55);

    await send(page, "Never mention the salary in messages.");
    await answered(page);
    await expect
        .poll(async () => JSON.stringify((await brief(request)).guidance).toLowerCase(), LONG)
        .toContain("salary");

    const card = page.locator('[data-card="plan"]').first();
    await expect(card.getByRole("region", { name: "Fit line", exact: true })).toContainText("55");

    const credits = card.getByRole("region", { name: "Credits", exact: true });
    await credits.getByRole("button", { name: "Edit credits" }).click();
    await credits.getByLabel("Provider credits this search may spend").fill(String(CREDITS));
    await credits.getByRole("button", { name: "Save" }).click();
    await expect(credits).toContainText(`Up to ${String(CREDITS)} provider credits`);
    expect((await searchOf(request, account, searchId)).rules.credits).toBe(CREDITS);
});

test("Start runs a sourcing round on People Data Labs and scores who it finds", async ({
    page,
    request,
}) => {
    await openAs(page, account, `/searches/${searchId}`);
    const card = page.locator('[data-card="plan"]').first();
    await card.getByRole("button", { name: "Start search" }).click();
    await expectStatus(page, /^Running/);

    const people = await eventually(
        () => peopleIn(request, account, searchId),
        (rows) => rows.length > 0 && rows.every((r) => r.fit !== null),
        300_000,
        "people found on People Data Labs and scored",
    );
    expect(people.length).toBeLessThanOrEqual(CREDITS);
    chosen = must([...people].sort((a, b) => (b.fit ?? 0) - (a.fit ?? 0))[0]);

    // The person sheet shows where they came from and how they fit, line by line.
    await openAs(page, account, `/people?candidate=${chosen.candidate_id}`);
    const sheet = personSheet(page);
    await expect(sheet.getByRole("heading", { name: chosen.name, level: 2 })).toBeVisible();
    await expect(sheet).toContainText("People Data Labs");
    // Each rubric line ends in its verdict and weight ("missed15%").
    await expect(
        sheet
            .getByRole("listitem")
            .filter({ hasText: /(met|partial|missed)\s*\d+%$/ })
            .first(),
    ).toBeVisible();
});

test("approving someone has the Writer draft their intro", async ({ page, request }) => {
    await openAs(page, account, `/people?candidate=${chosen.candidate_id}`);
    const sheet = personSheet(page);
    await sheet.getByRole("button", { name: "Approve", exact: true }).click();
    await expect
        .poll(
            async () =>
                (await peopleIn(request, account, searchId)).find(
                    (r) => r.candidate_id === chosen.candidate_id,
                )?.stage,
            LONG,
        )
        .toBe("approved");

    // Under "Approve intros" the drafted intro waits for the recruiter.
    await waitForDecisions(
        request,
        account,
        "message",
        1,
        { candidate: chosen.candidate_id },
        240_000,
    );
    await openAs(page, account, "/needs?tab=drafts");
    const draft = draftCard(page, chosen.name);
    await expect(draft).toBeVisible();
    await expect(draft.getByTestId("draft-status")).toHaveText("Waiting for your approval");
    const body = (await draft.getByTestId("draft-body").innerText()).trim();
    expect(body.length).toBeGreaterThan(80);
    expect(body.toLowerCase()).not.toMatch(/\$1[0-9]{2}k|salary/);
});

test("a rewrite from chat changes the waiting draft", async ({ page, request }) => {
    const before = must(
        (await messagesOf(request, account, chosen.candidate_id)).find((m) => m.status === "draft"),
    );
    await openAs(page, account, `/searches/${searchId}`);
    await send(page, `Make the intro to ${firstName(chosen.name)} shorter.`);
    await answered(page);
    const after = await eventually(
        () => messagesOf(request, account, chosen.candidate_id),
        (messages) => messages.some((m) => m.status === "draft" && m.body !== before.body),
        120_000,
        "the rewritten draft",
    );
    const rewritten = must(after.find((m) => m.status === "draft"));
    expect(rewritten.body.length).toBeLessThan(before.body.length);
});

test("Approve and send sends the intro from the recruiter's Gmail", async ({ page, request }) => {
    await openAs(page, account, "/needs?tab=drafts");
    await draftCard(page, chosen.name).getByRole("button", { name: "Approve and send" }).click();
    const [sent] = await waitForSent(request, account, chosen.candidate_id, 1, 120_000);
    // The fake Gmail's mailbox answers only when the stack's Gmail is the fake, and the intro is
    // the one email to anyone in it.
    expect((await outboxOf(request, account)).map((o) => o.gmail_id)).toEqual([
        must(sent).gmail_id,
    ]);
    expect(must(sent).subject.length).toBeGreaterThan(0);
    expect(must(sent).unsubscribe_url).toMatch(/\/u\//);
    await expect
        .poll(
            async () =>
                (await peopleIn(request, account, searchId)).find(
                    (r) => r.candidate_id === chosen.candidate_id,
                )?.stage,
            LONG,
        )
        .toBe("contacted");
});

test("a reply with a question is read, and interest is handed over", async ({ page, request }) => {
    await deliver(
        request,
        account,
        chosen.candidate_id,
        "Thanks for reaching out. Is the role remote, or would I need to be in Toronto?",
    );
    // The brief answers where the role is, so the answer goes on its own, or waits as a reply
    // decision if the model would rather ask. Either way the reply was read.
    await eventually(
        async () => ({
            sent: await sentTo(request, account, chosen.candidate_id),
            open: await openDecisions(request, account, { kind: "reply" }),
        }),
        ({ sent, open }) =>
            sent.length >= 2 || open.some((d) => d.candidate_id === chosen.candidate_id),
        240_000,
        "the question answered or asked about",
    );
    expect(
        (await peopleIn(request, account, searchId)).find(
            (r) => r.candidate_id === chosen.candidate_id,
        )?.stage,
    ).toBe("replied");

    await deliver(
        request,
        account,
        chosen.candidate_id,
        "That works for me. I'd be glad to talk, could we set up a call next week?",
    );
    await expect
        .poll(
            async () =>
                (await peopleIn(request, account, searchId)).find(
                    (r) => r.candidate_id === chosen.candidate_id,
                )?.stage,
            { timeout: 240_000 },
        )
        .toMatch(/^(interested|handed_off)$/);
    await openAs(page, account, "/needs");
    await expect(page.getByRole("main")).toContainText(chosen.name);
});

test("the day's run writes the morning brief on Today", async ({ page, request }) => {
    await runDay(request, account);
    const turns = await eventually(
        () => turnsOf(request, account, null),
        (rows) => rows.some((t) => t.kind === "update" && t.body.trim().length > 40),
        240_000,
        "the morning brief",
    );
    const summary = must(turns.find((t) => t.kind === "update")).body.trim();
    await openAs(page, account, "/");
    await expect(page.getByTestId("today-summary")).toContainText(
        must(summary.split("\n")[0]).slice(0, 30),
        { timeout: 30_000 },
    );
});

test("People, Activity and Ground rules show the search's work", async ({ page, request }) => {
    await openAs(page, account, "/people");
    await expect(page.getByRole("main")).toContainText(chosen.name);

    await page.goto("/activity");
    await expect(page.getByRole("main")).toContainText(chosen.name);
    const entries = await activityOf(request, account);
    expect(entries.length).toBeGreaterThan(5);

    await page.goto("/rules");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    expect((await searchesOf(request, account)).map((s) => s.id)).toContain(searchId);
});

test("pause, resume and close from chat", async ({ page, request }) => {
    await openAs(page, account, `/searches/${searchId}`);
    await send(page, "Pause this search for now.");
    await answered(page);
    await expect
        .poll(async () => (await searchOf(request, account, searchId)).status, LONG)
        .toBe("paused");

    await send(page, "Resume it.");
    await answered(page);
    await expect
        .poll(async () => (await searchOf(request, account, searchId)).status, LONG)
        .toBe("running");

    await send(page, "Close the search, we filled the role.");
    await answered(page);
    // Closing is a decision Parley may ask to confirm.
    await eventually(
        async () => ({
            status: (await searchOf(request, account, searchId)).status,
            open: await openDecisions(request, account, { search: searchId }),
        }),
        ({ status, open }) => status === "closed" || open.some((d) => d.kind === "proposal"),
        120_000,
        "the search closed, or a confirmation asked",
    );
});
