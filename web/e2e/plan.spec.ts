import { fileURLToPath } from "node:url";

import type { Locator, Page } from "@playwright/test";

import {
    expect,
    test,
    eventually,
    messagesOf,
    openAs,
    openDecisions,
    personSheet,
    proposalCards,
    readyRecruiter,
    resolve,
    waitForCandidate,
    waitForDecisions,
    waitForSent,
    type PeopleRow,
    parleyTurns,
    closeSearchMenu,
    thread,
    JOB_DESCRIPTION,
    JOB_TITLE,
    planCard,
    openSearchMenu,
    replied,
    searchesOf,
    searchOf,
    send,
    signedInAt,
    sidebar,
    expectStatus,
} from "./helpers";
import { must } from "../src/test/helpers";

/* A search's plan, from the description to Start: the recruiter pastes or attaches the role on
   New search, Parley (FakeLLM's Planner) drafts the plan card, the recruiter changes it in chat
   and on the card, and Start sets the search running, which starts its SearchWorkflow. */

const PDF_FIXTURE = fileURLToPath(new URL("./fixtures/job-description.pdf", import.meta.url));
const SCAN_FIXTURE = fileURLToPath(new URL("./fixtures/scan.pdf", import.meta.url));
const CHANGED_NOTE = "This part of the plan changed after you opened it. Here's the latest.";

test("a pasted description becomes a plan, edited in chat and on the card, then started", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new", "/new");
    await expect(page.getByRole("heading", { name: "New search", level: 1 })).toBeVisible();
    await send(page, JOB_DESCRIPTION, "Job description");

    await expect(page).toHaveURL(/\/searches\/[^/?]+$/);
    const card = planCard(page, JOB_TITLE).first();
    await expect(card).toBeVisible({ timeout: 20_000 });
    await expect(card.getByRole("region", { name: "Role", exact: true })).toContainText("Lakeview");
    await expect(card.getByRole("region", { name: "Role", exact: true })).toContainText(
        "$180k to $210k CAD",
    );
    await expectStatus(page, /^Draft/);
    await replied(page);
    // The suggestions come from the plan: a higher fit line, and nothing about where the role is.
    await expect(page.getByRole("button", { name: /^Raise the fit line to \d+$/ })).toBeVisible();
    await expect(page.getByRole("button", { name: /remote/i })).toHaveCount(0);

    // Standing guidance from chat lands in the plan's Guidance section.
    await send(page, "Never mention the salary range.");
    await replied(page);
    await expect(card.getByRole("region", { name: "Guidance", exact: true })).toContainText(
        "Never mention the salary range.",
    );

    // A rubric change from chat.
    const [search] = await searchesOf(request, account);
    const before = (await searchOf(request, account, must(search).id)).brief.rubric.value;
    const rubric = card.getByRole("region", { name: "How I'll score", exact: true });
    const shown = await rubric.innerText();
    await send(page, "Weight Python more");
    await replied(page);
    await expect
        .poll(async () =>
            JSON.stringify((await searchOf(request, account, must(search).id)).brief.rubric.value),
        )
        .not.toBe(JSON.stringify(before));
    await expect(rubric).not.toHaveText(shown);

    // The fit line, edited on the card.
    const line = card.getByRole("region", { name: "Fit line", exact: true });
    await line.getByRole("button", { name: "Edit fit line" }).click();
    await line.getByLabel("Propose people scoring at or above").fill("85");
    await line.getByRole("button", { name: "Save" }).click();
    await expect(line).toContainText("85");
    expect((await searchOf(request, account, must(search).id)).brief.line.value).toBe(85);

    // Start: the search runs, and the header says so.
    await card.getByRole("button", { name: "Start search" }).click();
    await expectStatus(page, /^Running/);
    await expect(card.getByText("Running", { exact: true })).toBeVisible();
    await expect(
        (await openSearchMenu(page)).getByRole("list", { name: "Pipeline" }),
    ).toBeVisible();
    await closeSearchMenu(page);
    expect((await searchOf(request, account, must(search).id)).status).toBe("running");
    // Just started, with nobody approved: no night to report on and nobody to find more like.
    await expect(page.getByRole("button", { name: "Lower the fit line to 80" })).toBeVisible();
    await expect(page.getByRole("button", { name: "What happened overnight?" })).toHaveCount(0);
    await expect(
        page.getByRole("button", { name: "Find more people like the ones I approved" }),
    ).toHaveCount(0);
});

test("an attached PDF is read and Parley plans from its text", async ({ page, request }) => {
    await signedInAt(page, request, "new", "/new");
    await page.getByTestId("attach-input").setInputFiles(PDF_FIXTURE);
    const attached = page.getByRole("list", { name: "Attached files" });
    await expect(attached.getByText("job-description.pdf")).toBeVisible();
    await expect(attached.getByText("2 pages")).toBeVisible();
    await send(page, "New req from the data team.", "Job description");

    await expect(page).toHaveURL(/\/searches\/[^/?]+$/);
    const mine = thread(page).getByRole("article", { name: /, you$/ });
    await expect(mine.getByRole("region", { name: "File: job-description.pdf" })).toContainText(
        "2 pages",
    );
    // FakeLLM's Planner only sees the description through the text pypdf extracted.
    await expect(parleyTurns(page).first()).toBeVisible({ timeout: 20_000 });
    const card = planCard(page, JOB_TITLE).first();
    await expect(card.getByRole("region", { name: "Role", exact: true })).toContainText(
        "$180k to $210k CAD",
    );
    await expect(
        page.getByRole("navigation", { name: "Searches" }).getByRole("link", { name: JOB_TITLE }),
    ).toBeVisible();

    // The file card shows the first lines; Open shows the whole text, the second page too.
    const file = mine.getByRole("region", { name: "File: job-description.pdf" });
    await expect(file).not.toContainText("Mentor two engineers on the data team.");
    await file.getByRole("button", { name: "Open" }).click();
    await expect(file).toContainText("Mentor two engineers on the data team.");
    await file.getByRole("button", { name: "Show less" }).click();
    await expect(file.getByRole("button", { name: "Open" })).toHaveAttribute(
        "aria-expanded",
        "false",
    );
    await expect(file).not.toContainText("Mentor two engineers on the data team.");
});

test("the plan view shows the brief and the search's rules, and a rule change saves", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "drafting", "/");
    const [search] = await searchesOf(request, account);
    await page.goto(`/searches/${must(search).id}?view=plan`);
    const card = planCard(page, must(search).title);
    await expect(card).toBeVisible();
    const target = card.getByRole("region", { name: "In outreach", exact: true });
    await target.getByRole("button", { name: "Edit in outreach" }).click();
    await target.getByLabel("People in outreach at a time").fill("12");
    await target.getByRole("button", { name: "Save" }).click();
    await expect(target).toContainText("12");
    expect((await searchOf(request, account, must(search).id)).rules.target).toBe(12);
    await expect(target.getByRole("button", { name: "Use my default" })).toBeVisible();
    await target.getByRole("button", { name: "Use my default" }).click();
    await expect(target.getByRole("button", { name: "Use my default" })).toHaveCount(0);
    await expect
        .poll(async () => (await searchOf(request, account, must(search).id)).rules.target ?? null)
        .toBeNull();
});

/** One part of the plan card, by its title. */
function part(card: Locator, name: string): Locator {
    return card.getByRole("region", { name, exact: true });
}

test("every part of the plan is edited on the card, and a reload shows what was saved", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "drafting", "/");
    const [summary] = await searchesOf(request, account);
    const id = must(summary).id;
    const before = await searchOf(request, account, id);
    await page.goto(`/searches/${id}?view=plan`);
    const card = planCard(page, before.title);
    await expect(card).toBeVisible();

    const role = part(card, "Role");
    await role.getByRole("button", { name: "Edit role" }).click();
    await role.getByLabel("Company", { exact: true }).fill("Harbourline");
    await role.getByRole("button", { name: "Save" }).click();
    await expect(role).toContainText("Harbourline");

    const objective = part(card, "Objective");
    await objective.getByRole("button", { name: "Edit objective" }).click();
    await objective
        .getByLabel("What this search should achieve")
        .fill("Hire one engineer to own payouts reconciliation.");
    await objective.getByRole("button", { name: "Save" }).click();
    await expect(objective).toContainText("Hire one engineer to own payouts reconciliation.");

    const criteria = part(card, "Who to look for");
    await criteria.getByRole("button", { name: "Edit who to look for" }).click();
    await criteria.getByLabel("Must have").fill("Go\nPostgres\nPayments");
    await criteria.getByRole("button", { name: "Save" }).click();
    await expect(criteria).toContainText("Postgres");

    // The rubric: a line added with its weight, the first line's weight changed, the second removed.
    const lines = before.brief.rubric.value;
    const rubric = part(card, "How I'll score");
    await rubric.getByRole("button", { name: "Edit how I'll score" }).click();
    await rubric.getByRole("button", { name: "Add line" }).click();
    const added = String(lines.length + 1);
    await rubric.getByLabel(`Rubric line ${added}`).fill("Ledger design");
    await rubric.getByLabel(`Weight for line ${added}`).fill("25");
    await rubric.getByLabel("Weight for line 1").fill("40");
    await rubric.getByRole("button", { name: "Remove line 2" }).click();
    await rubric.getByRole("button", { name: "Save" }).click();
    await expect(rubric).toContainText("Ledger design");
    const rubricAfter = [
        { ...must(lines[0]), weight: 40 },
        ...lines.slice(2),
        { line: "Ledger design", detail: "", weight: 25 },
    ];
    // Scoring divides by the total, so the card shows each line's share, and the shares add up
    // to 100 whatever the weights add up to.
    const total = rubricAfter.reduce((sum, l) => sum + l.weight, 0);
    const shares = [...(await rubric.innerText()).matchAll(/(\d+)%/g)].map((m) => Number(m[1]));
    expect(shares).toHaveLength(rubricAfter.length);
    expect(shares.reduce((sum, n) => sum + n, 0)).toBe(100);
    expect(Math.abs(must(shares[0]) - (40 * 100) / total)).toBeLessThan(1);

    const guidance = part(card, "Guidance");
    await guidance.getByRole("button", { name: "Edit guidance" }).click();
    await guidance
        .getByLabel("Standing instructions for Parley's writing")
        .fill("Keep intros under 120 words.\nName the payouts team.");
    await guidance.getByRole("button", { name: "Save" }).click();
    await expect(guidance).toContainText("Name the payouts team.");

    const autonomy = part(card, "Autonomy");
    await autonomy.getByRole("button", { name: "Edit autonomy" }).click();
    await autonomy
        .getByRole("radiogroup", { name: "Autonomy for this search" })
        .getByRole("radio", { name: /Review everything/ })
        .click();
    await autonomy.getByRole("button", { name: "Save" }).click();
    await expect(autonomy).toContainText("Review everything");
    await expect(autonomy).toContainText("This search");

    // The sequence: the last step removed, the second moved to day 2 on LinkedIn, one added.
    const sequence = part(card, "Sequence");
    await sequence.getByRole("button", { name: "Edit sequence" }).click();
    const steps = before.effective.sequence;
    await sequence.getByRole("button", { name: `Remove step ${String(steps.length)}` }).click();
    await sequence.getByLabel("Day for step 2").fill("2");
    await sequence.getByLabel("Channel for step 2").selectOption("linkedin");
    await sequence.getByRole("button", { name: "Add step" }).click();
    const last = String(steps.length);
    await sequence.getByLabel(`Day for step ${last}`).fill("9");
    await sequence.getByLabel(`Label for step ${last}`).fill("Last note");
    await sequence.getByRole("button", { name: "Save" }).click();
    await expect(sequence).toContainText("Last note");
    const sequenceAfter = [
        must(steps[0]),
        { ...must(steps[1]), day: 2, channel: "linkedin" },
        ...steps.slice(2, -1),
        { day: 9, channel: "email", label: "Last note" },
    ];

    const answers = part(card, "Answers alone");
    await expect(answers).toContainText("Under Review everything, every answer waits for you.");
    await answers.getByRole("button", { name: "Edit answers alone" }).click();
    await answers.getByRole("checkbox", { name: /Not now/ }).uncheck();
    await answers.getByRole("button", { name: "Save" }).click();
    await expect(answers).not.toContainText("Not now");

    const handoff = part(card, "Hand off when");
    await handoff.getByRole("button", { name: "Edit hand off when" }).click();
    await handoff
        .getByLabel("Hand off when the person")
        .fill("asks about equity\nmentions a competing offer");
    await handoff.getByRole("button", { name: "Save" }).click();
    await expect(handoff).toContainText("mentions a competing offer");

    const credits = part(card, "Credits");
    await credits.getByRole("button", { name: "Edit credits" }).click();
    await credits.getByLabel("Provider credits this search may spend").fill("250");
    await credits.getByRole("button", { name: "Save" }).click();
    await expect(credits).toContainText("Up to 250 provider credits");

    const saved = await searchOf(request, account, id);
    expect(saved.brief.role.value.company).toBe("Harbourline");
    expect(saved.brief.objective.value).toBe("Hire one engineer to own payouts reconciliation.");
    expect(saved.brief.criteria.value.must).toEqual(["Go", "Postgres", "Payments"]);
    expect(saved.brief.rubric.value).toEqual(rubricAfter);
    expect(saved.brief.guidance.value).toEqual([
        "Keep intros under 120 words.",
        "Name the payouts team.",
    ]);
    expect(saved.rules).toMatchObject({
        autonomy: "everything",
        sequence: sequenceAfter,
        handoff: ["asks about equity", "mentions a competing offer"],
        credits: 250,
    });
    expect(saved.rules.answers).not.toContain("not_now");

    await page.reload();
    const again = planCard(page, before.title);
    await expect(part(again, "Role")).toContainText("Harbourline");
    await expect(part(again, "Objective")).toContainText("payouts reconciliation");
    await expect(part(again, "Who to look for")).toContainText("Postgres");
    await expect(part(again, "How I'll score")).toContainText("Ledger design");
    await expect(part(again, "How I'll score")).toContainText(`${String(shares.at(-1))}%`);
    await expect(part(again, "Guidance")).toContainText("Keep intros under 120 words.");
    await expect(part(again, "Autonomy")).toContainText("Review everything");
    await expect(part(again, "Sequence")).toContainText("Day 2");
    await expect(part(again, "Sequence")).toContainText("Last note");
    await expect(part(again, "Answers alone")).not.toContainText("Not now");
    await expect(part(again, "Hand off when")).toContainText("asks about equity");
    await expect(part(again, "Credits")).toContainText("Up to 250 provider credits");
    await expect(
        part(again, "Credits").getByRole("button", { name: "Use my default" }),
    ).toBeVisible();
});

test("a follow-up added to the sequence on the plan card is scheduled for its day and goes", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { autonomy: "intros" });
    await openAs(page, account, `/searches/${search.id}?view=plan`);
    const card = planCard(page, search.title);
    const sequence = part(card, "Sequence");
    await sequence.getByRole("button", { name: "Edit sequence" }).click();
    await sequence.getByRole("button", { name: "Add step" }).click();
    await expect(sequence.getByLabel("Day for step 2")).toHaveValue("3");
    await sequence.getByLabel("Day for step 2").fill("1");
    await sequence.getByRole("button", { name: "Save" }).click();
    await expect(sequence).toContainText("Day 1");
    expect((await searchOf(request, account, search.id)).rules.sequence).toEqual([
        { day: 0, channel: "email", label: "Intro", inmail: false },
        { day: 1, channel: "email", label: "Follow-up", inmail: false },
    ]);
    await card.getByRole("button", { name: "Start search" }).click();
    await expectStatus(page, /^Running/);

    const [person] = await waitForDecisions(
        request,
        account,
        "person",
        1,
        { search: search.id },
        120_000,
    );
    const candidate = must(must(person).candidate_id);
    await resolve(request, account, must(person).id, "approve");
    const [intro] = await waitForDecisions(request, account, "message", 1, { candidate });
    await resolve(request, account, must(intro).id, "approve");
    await waitForSent(request, account, candidate);

    // Day 1 is six seconds after the intro under TIME_SCALE; day 3 would have been eighteen.
    const sentAt = Date.parse(
        must((await messagesOf(request, account, candidate)).find((m) => m.key === "step:0"))
            .sent_at ?? "",
    );
    const dueIn = (r: PeopleRow) =>
        r.next_step?.kind === "send" && r.next_step.at ? Date.parse(r.next_step.at) - sentAt : 0;
    const row = await waitForCandidate(
        request,
        account,
        search.id,
        candidate,
        (r) => dueIn(r) > 1_000,
        30_000,
        "the follow-up scheduled",
    );
    const due = dueIn(row);
    expect(due).toBeGreaterThanOrEqual(5_000);
    // Under day 3's eighteen seconds, with room for a busy worker that stores the time late.
    expect(due).toBeLessThan(17_500);

    await waitForSent(request, account, candidate, 2, 45_000);
    await openAs(page, account, `/people?candidate=${candidate}`);
    const timeline = personSheet(page).getByRole("list", { name: "Sent, received and scheduled" });
    await expect(timeline.getByRole("button", { name: /Sent/ })).toHaveCount(2);
});

test("credits set on the plan card are kept, and a round that reaches them stops and asks", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search } = await readyRecruiter(request);
    await openAs(page, account, `/searches/${search.id}?view=plan`);
    const credits = part(planCard(page, search.title), "Credits");
    await expect(credits).toContainText("Your default");
    await credits.getByRole("button", { name: "Edit credits" }).click();
    await credits.getByLabel("Provider credits this search may spend").fill("100001");
    await credits.getByRole("button", { name: "Save" }).click();
    await expect(credits.getByRole("alert")).toHaveText("Use a whole number from 0 to 100,000.");
    await credits.getByLabel("Provider credits this search may spend").fill("0");
    await credits.getByRole("button", { name: "Save" }).click();
    await expect(credits).toContainText("Up to 0 provider credits");

    await page.reload();
    const card = planCard(page, search.title);
    await expect(part(card, "Credits")).toContainText("Up to 0 provider credits");
    await expect(part(card, "Credits")).toContainText("This search");
    expect((await searchOf(request, account, search.id)).rules.credits).toBe(0);

    await card.getByRole("button", { name: "Start search" }).click();
    await expectStatus(page, /^Running/);
    await eventually(
        () => openDecisions(request, account, { kind: "proposal", search: search.id }),
        (open) => open.some((d) => d.text.includes("provider credits")),
        45_000,
        "the credits suggestion",
    );
    expect(
        await openDecisions(request, account, { kind: "person", search: search.id }),
    ).toHaveLength(0);
    await page.goto(`/searches/${search.id}`);
    await expect(proposalCards(page).last()).toContainText("has used its 0 provider credits");
});

test("the composer refuses files it can't take, lets one be removed, and a suggestion sends with Send", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new", "/new");
    const input = page.getByTestId("attach-input");
    await input.setInputFiles({
        name: "photo.png",
        mimeType: "image/png",
        buffer: Buffer.from("not a job description"),
    });
    await input.setInputFiles({
        name: "huge.txt",
        mimeType: "text/plain",
        buffer: Buffer.alloc(10 * 1024 * 1024 + 1, "a"),
    });
    await expect(
        page.getByText(
            "photo.png isn't a PDF, CSV or text file. Attach a PDF, a .csv, a .txt or a .md file.",
        ),
    ).toBeVisible();
    await expect(
        page.getByText("huge.txt is larger than 10 MB. Attach a smaller file or paste the text."),
    ).toBeVisible();

    // A PDF with no text passes the checks in the page, and the API says why it can't be read.
    await input.setInputFiles(SCAN_FIXTURE);
    await expect(
        page.getByText(
            "scan.pdf couldn't be uploaded. This PDF has no text Parley can read. It may be a scan; paste the text instead.",
        ),
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "Send", exact: true })).toBeDisabled();

    await input.setInputFiles(PDF_FIXTURE);
    const attached = page.getByRole("list", { name: "Attached files" });
    await expect(attached.getByText("2 pages")).toBeVisible();
    for (const name of ["photo.png", "huge.txt", "scan.pdf", "job-description.pdf"])
        await attached.getByRole("button", { name: `Remove ${name}` }).click();
    await expect(attached).toHaveCount(0);
    await expect(page.getByText("photo.png isn't a PDF")).toHaveCount(0);
    await expect(page.getByText("scan.pdf couldn't be uploaded.")).toHaveCount(0);

    // Sent with the button, not Enter, and with no file on it.
    await page.getByLabel("Job description").fill(JOB_DESCRIPTION);
    await page.getByRole("button", { name: "Send", exact: true }).click();
    await expect(page).toHaveURL(/\/searches\/[^/?]+$/);
    const card = planCard(page, JOB_TITLE).first();
    await expect(card).toBeVisible({ timeout: 20_000 });
    await replied(page);
    await expect(
        thread(page)
            .getByRole("article", { name: /, you$/ })
            .getByRole("region", {
                name: /^File: /,
            }),
    ).toHaveCount(0);

    // A suggestion fills the composer; Send sends it, and Parley changes the plan.
    await page.getByRole("button", { name: "Raise the fit line to 85" }).click();
    await expect(page.getByLabel("Message Parley")).toHaveValue("Raise the fit line to 85");
    await page.getByRole("button", { name: "Send", exact: true }).click();
    await replied(page);
    await expect(part(card, "Fit line")).toContainText("85");
    const [search] = await searchesOf(request, account);
    expect((await searchOf(request, account, must(search).id)).brief.line.value).toBe(85);
});

test("renaming the role on the card renames the search everywhere, and a reload keeps it", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "drafting", "/");
    const [summary] = await searchesOf(request, account);
    const id = must(summary).id;
    await page.goto(`/searches/${id}?view=plan`);
    const role = part(planCard(page, must(summary).title), "Role");
    await role.getByRole("button", { name: "Edit role" }).click();
    const renamed = "Staff Backend Engineer, Payments";
    await role.getByLabel("Title", { exact: true }).fill(renamed);
    await role.getByRole("button", { name: "Save" }).click();

    const link = sidebar(page)
        .getByRole("navigation", { name: "Searches" })
        .getByRole("link", { name: renamed });
    for (const reloaded of [false, true]) {
        if (reloaded) await page.reload();
        await expect(part(planCard(page, renamed), "Role")).toContainText(renamed);
        await expect(page.getByRole("heading", { level: 1 })).toHaveText(renamed);
        await expect(page.getByTitle("About this search")).toContainText(renamed);
        await expect(link).toBeVisible();
    }
    expect((await searchOf(request, account, id)).title).toBe(renamed);
});

test("a guidance line from chat in one tab shows on the plan in another, and an edit there keeps it", async ({
    page,
    context,
    request,
}) => {
    const account = await signedInAt(page, request, "drafting", "/");
    const [summary] = await searchesOf(request, account);
    const id = must(summary).id;
    const before = (await searchOf(request, account, id)).brief.guidance.value;
    await page.goto(`/searches/${id}`);
    const other = await context.newPage();
    await other.goto(`/searches/${id}?view=plan`);
    const guidance = part(planCard(other, must(summary).title), "Guidance");
    await expect(guidance).toBeVisible();

    const chip = page.getByRole("button", { name: "Never mention the salary range", exact: true });
    await expect(chip).toBeVisible();
    await send(page, "Never mention the salary range.");
    await replied(page);
    await expect(guidance).toContainText("Never mention the salary range.");
    // The suggestion isn't offered again once the plan holds it.
    await expect(chip).toHaveCount(0);

    await guidance.getByRole("button", { name: "Edit guidance" }).click();
    const box = guidance.getByLabel("Standing instructions for Parley's writing");
    const shown = await box.inputValue();
    expect(shown).toContain("Never mention the salary range.");
    await box.fill(`${shown}\nAlways lead with the team.`);
    await guidance.getByRole("button", { name: "Save" }).click();
    await expect(box).toHaveCount(0);
    await expect(guidance).toContainText("Always lead with the team.");
    await expect
        .poll(async () => (await searchOf(request, account, id)).brief.guidance.value)
        .toEqual([...before, "Never mention the salary range.", "Always lead with the team."]);
});

/** Headless Chromium reports every tab as visible, so a tab switch is emulated the way a browser
    reports one to the page: `document.visibilityState` changes and `visibilitychange` fires. */
async function switchTab(page: Page, to: "hidden" | "visible") {
    await page.evaluate((state) => {
        Object.defineProperty(document, "visibilityState", {
            configurable: true,
            get: () => state,
        });
        Object.defineProperty(document, "hidden", {
            configurable: true,
            get: () => state === "hidden",
        });
        document.dispatchEvent(new Event("visibilitychange"));
    }, to);
}

test("a guidance line saved on the search in another tab shows on Today's plan once the recruiter switches back", async ({
    page,
    context,
    request,
}) => {
    const account = await signedInAt(page, request, "new");
    await send(page, JOB_DESCRIPTION);
    const today = part(planCard(page, JOB_TITLE), "Guidance");
    await expect(today).toContainText("No standing instructions", { timeout: 20_000 });
    await replied(page);
    const [search] = await searchesOf(request, account);

    await switchTab(page, "hidden");
    const other = await context.newPage();
    await other.goto(`/searches/${must(search).id}?view=plan`);
    const guidance = part(planCard(other, JOB_TITLE), "Guidance");
    await guidance.getByRole("button", { name: "Edit guidance" }).click();
    const box = guidance.getByLabel("Standing instructions for Parley's writing");
    await box.fill("Never mention the salary range.");
    await guidance.getByRole("button", { name: "Save" }).click();
    await expect(box).toHaveCount(0);
    await expect(guidance).toContainText("Never mention the salary range.");

    await expect(today).toContainText("No standing instructions");
    await page.bringToFront();
    await switchTab(page, "visible");
    await expect(today).toContainText("Never mention the salary range.");
});

test("a plan editor opened before another tab saved the same part shows the latest, so both changes are kept", async ({
    page,
    context,
    request,
}) => {
    const account = await signedInAt(page, request, "drafting", "/");
    const [summary] = await searchesOf(request, account);
    const id = must(summary).id;
    const before = (await searchOf(request, account, id)).brief.guidance.value;
    await page.goto(`/searches/${id}?view=plan`);
    const mine = part(planCard(page, must(summary).title), "Guidance");
    await mine.getByRole("button", { name: "Edit guidance" }).click();
    const box = mine.getByLabel("Standing instructions for Parley's writing");
    const opened = await box.inputValue();

    const other = await context.newPage();
    await other.goto(`/searches/${id}?view=plan`);
    const theirs = part(planCard(other, must(summary).title), "Guidance");
    await theirs.getByRole("button", { name: "Edit guidance" }).click();
    const theirBox = theirs.getByLabel("Standing instructions for Parley's writing");
    await theirBox.fill(`${await theirBox.inputValue()}\nNever mention the salary range.`);
    await theirs.getByRole("button", { name: "Save" }).click();
    await expect(theirBox).toHaveCount(0);
    await expect(theirs).toContainText("Never mention the salary range.");

    await page.bringToFront();
    await box.fill(`${opened}\nAlways lead with the team.`);
    await mine.getByRole("button", { name: "Save" }).click();
    await expect(mine.getByRole("alert")).toHaveText(CHANGED_NOTE);
    await expect(mine).toContainText("Never mention the salary range.");
    await expect(box).toHaveValue(/Always lead with the team\.$/);
    await box.fill(`${await box.inputValue()}\nNever mention the salary range.`);
    await mine.getByRole("button", { name: "Save" }).click();
    await expect(box).toHaveCount(0);
    await expect(mine).toContainText("Never mention the salary range.");
    await expect(mine).toContainText("Always lead with the team.");
    await expect
        .poll(async () => (await searchOf(request, account, id)).brief.guidance.value)
        .toEqual([...before, "Always lead with the team.", "Never mention the salary range."]);
});

test("a plan section opened while Parley is still replying stays open with what was typed", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "drafting", "/");
    const [summary] = await searchesOf(request, account);
    const id = must(summary).id;
    await page.goto(`/searches/${id}`);
    await send(page, "Raise the fit line to 82 simulate a slow reply");

    const busy = thread(page).locator('article[aria-busy="true"]');
    const streaming = part(
        busy.getByRole("region", { name: `Plan: ${must(summary).title}` }),
        "Fit line",
    );
    await streaming.getByRole("button", { name: "Edit fit line" }).click({ timeout: 20_000 });
    await streaming.getByLabel("Propose people scoring at or above").fill("77");
    await replied(page);
    await expect(busy).toHaveCount(0);

    const line = part(planCard(page, must(summary).title).last(), "Fit line");
    const input = line.getByLabel("Propose people scoring at or above");
    await expect(input).toHaveValue("77");
    // Parley raised the line after the editor opened, so the first save shows what it set and
    // keeps what was typed; the second goes on top of it.
    await line.getByRole("button", { name: "Save" }).click();
    await expect(line.getByRole("alert")).toHaveText(CHANGED_NOTE);
    await expect(line).toContainText("82");
    await expect(input).toHaveValue("77");
    await line.getByRole("button", { name: "Save" }).click();
    await expect(input).toHaveCount(0);
    await expect(line).toContainText("77");
    expect((await searchOf(request, account, id)).brief.line.value).toBe(77);
});

test("a section editor refuses a value it can't save, and Cancel or Escape leaves the plan as it was", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "drafting", "/");
    const [summary] = await searchesOf(request, account);
    const id = must(summary).id;
    const before = (await searchOf(request, account, id)).brief;
    await page.goto(`/searches/${id}?view=plan`);
    const card = planCard(page, must(summary).title);

    const role = part(card, "Role");
    await role.getByRole("button", { name: "Edit role" }).click();
    await role.getByLabel("Title", { exact: true }).fill("");
    await role.getByRole("button", { name: "Save" }).click();
    await expect(role.getByRole("alert")).toHaveText("Give the role a title.");
    await role.getByRole("button", { name: "Cancel" }).click();
    await expect(role.getByLabel("Title", { exact: true })).toHaveCount(0);

    const criteria = part(card, "Who to look for");
    await criteria.getByRole("button", { name: "Edit who to look for" }).click();
    for (const label of ["Must have", "Nice to have", "Titles"])
        await criteria.getByLabel(label, { exact: true }).fill("");
    await criteria.getByRole("button", { name: "Save" }).click();
    await expect(criteria.getByRole("alert")).toHaveText(
        "Add at least one must-have, nice-to-have or title.",
    );
    await criteria.getByRole("button", { name: "Cancel" }).click();

    const rubric = part(card, "How I'll score");
    await rubric.getByRole("button", { name: "Edit how I'll score" }).click();
    await rubric.getByLabel("Weight for line 1").fill("150");
    await rubric.getByRole("button", { name: "Save" }).click();
    await expect(rubric.getByRole("alert")).toHaveText("Weights are whole numbers from 0 to 100.");
    await rubric.getByLabel("Weight for line 1").press("Escape");
    await expect(rubric.getByLabel("Weight for line 1")).toHaveCount(0);

    await page.reload();
    await expect(part(planCard(page, must(summary).title), "Role")).toContainText(
        before.role.value.title,
    );
    const after = (await searchOf(request, account, id)).brief;
    expect(after.role).toEqual(before.role);
    expect(after.criteria).toEqual(before.criteria);
    expect(after.rubric).toEqual(before.rubric);
});

test("a message takes up to five files, and a send that doesn't go through keeps them", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "drafting", "/");
    const [summary] = await searchesOf(request, account);
    await page.goto(`/searches/${must(summary).id}`);
    const note = (n: number) => ({
        name: `note-${String(n)}.txt`,
        mimeType: "text/plain",
        buffer: Buffer.from(`Note ${String(n)} about the role.`),
    });
    await page.getByTestId("attach-input").setInputFiles([1, 2, 3, 4, 5, 6].map(note));
    const attached = page.getByRole("list", { name: "Attached files" });
    await expect(
        page.getByText("note-6.txt wasn't attached. A message takes up to five files."),
    ).toBeVisible();
    await attached.getByRole("button", { name: "Remove note-6.txt" }).click();
    await expect(attached.getByRole("listitem")).toHaveCount(5);

    // The connection drops before the API has the message: the text and the files come back.
    await page.route("**/api/chat", (route) => route.abort("failed"));
    await send(page, "Notes from the hiring manager.");
    await expect(page.getByText("Parley's server can't be reached.")).toBeVisible();
    await expect(page.getByLabel("Message Parley")).toHaveValue("Notes from the hiring manager.");
    await expect(attached.getByRole("listitem")).toHaveCount(5);
    await page.unroute("**/api/chat");

    await page.getByRole("button", { name: "Send", exact: true }).click();
    const mine = thread(page)
        .getByRole("article", { name: /, you$/ })
        .last();
    await expect(mine.getByRole("region", { name: /^File: note-/ })).toHaveCount(5);
    await expect(attached).toHaveCount(0);
    await replied(page);
});
