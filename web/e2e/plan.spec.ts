import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import {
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
    expectStatus,
} from "./helpers";
import { must } from "../src/test/must";

/* A search's plan, from the description to Start: the recruiter pastes or attaches the role on
   New search, Parley (FakeLLM's Planner) drafts the plan card, the recruiter changes it in chat
   and on the card, and Start sets the search running, which starts its SearchWorkflow. */

const PDF_FIXTURE = fileURLToPath(new URL("./fixtures/job-description.pdf", import.meta.url));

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
