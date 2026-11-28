import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test, type Locator, type Page } from "@playwright/test";

import { API_URL, JOB_DESCRIPTION, JOB_TITLE, firstSearch, newAccount, openAs, planCard, send, signedInAt, thread } from "./helpers";

/* New search on the real stack: paste a description or attach it, land in the new search's
   thread with Parley's plan, the sidebar picks up the title, and the composer's attach checks,
   removal and errors, and the loading states while a file uploads, a search is created or About
  this search loads. FakeLLM's Planner writes the brief from the description. */

const PDF_FIXTURE = fileURLToPath(new URL("./fixtures/job-description.pdf", import.meta.url));

function fileWith(name: string, contents: string): string {
  const dir = mkdtempSync(join(tmpdir(), "parley-e2e-"));
  const path = join(dir, name);
  writeFileSync(path, contents);
  return path;
}

test("pasting a description starts a search and Parley replies with a plan", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/new");
  await expect(page.getByRole("heading", { name: "New search", level: 1 })).toBeVisible();
  const box = page.getByLabel("Job description");
  await expect(box).toBeFocused();
  await expect(page.getByRole("button", { name: "Send" })).toBeDisabled();
  await box.fill(JOB_DESCRIPTION);
  await box.press("Enter");

  await expect(page).toHaveURL(/\/searches\/[^/]+$/);
  const log = thread(page);
  await expect(log.getByRole("article", { name: /, you$/ })).toContainText("Lakeview is hiring a Staff Data Engineer");
  const reply = log.getByRole("article", { name: "Parley, Planner" });
  await expect(reply).toContainText(`Here's a plan for ${JOB_TITLE}.`);
  const card = planCard(page, JOB_TITLE);
  await expect(card).toBeVisible();
  await expect(card.getByRole("region", { name: "Role", exact: true })).toContainText("Lakeview");
  await expect(card.getByRole("region", { name: "Role", exact: true })).toContainText("$180k to $210k CAD");
  await expect(card.getByRole("button", { name: "Start search" })).toBeEnabled();

  // The search took the plan's title everywhere.
  await expect(page.getByRole("navigation", { name: "Searches" }).getByRole("link", { name: JOB_TITLE })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(JOB_TITLE);
});

test("attaching the description as a file sends it with the message", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/new");
  // Longer than the card's four-line preview, so Open has more to show.
  const longer = `${JOB_DESCRIPTION}\n\nWhat you'll do\nRun the nightly pricing jobs.\nOwn the warehouse models.\nMentor two engineers.`;
  await page.getByTestId("attach-input").setInputFiles(fileWith("staff-data-engineer.txt", longer));
  const attached = page.getByRole("list", { name: "Attached files" });
  await expect(attached.getByText("staff-data-engineer.txt")).toBeVisible();
  await expect(attached.getByText("1 page")).toBeVisible();
  await page.getByLabel("Job description").fill("New req from the data team.");
  await page.getByRole("button", { name: "Send" }).click();

  await expect(page).toHaveURL(/\/searches\/[^/]+$/);
  const mine = thread(page).getByRole("article", { name: /, you$/ });
  await expect(mine).toContainText("New req from the data team.");
  await expect(mine.getByRole("region", { name: "File: staff-data-engineer.txt" })).toBeVisible();
  await expect(planCard(page, JOB_TITLE)).toBeVisible();

  // The stored file card opens to the whole extracted text.
  await page.reload();
  const file = thread(page).getByRole("region", { name: "File: staff-data-engineer.txt" });
  await expect(file).toBeVisible();
  await expect(file).not.toContainText("Mentor two engineers.");
  await file.getByRole("button", { name: "Open" }).click();
  await expect(file).toContainText("Mentor two engineers.");
  await file.getByRole("button", { name: "Show less" }).click();
  await expect(file.getByRole("button", { name: "Open" })).toBeVisible();
});

test("attaching a real PDF reads both pages and Parley plans from the text", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/new");
  // A two-page PDF: page 1 is JOB_DESCRIPTION, page 2 is what the role does. The API reads it
  // with pypdf, so this runs the real extractor end to end.
  await page.getByTestId("attach-input").setInputFiles(PDF_FIXTURE);
  const attached = page.getByRole("list", { name: "Attached files" });
  await expect(attached.getByText("job-description.pdf")).toBeVisible();
  await expect(attached.getByText("2 pages")).toBeVisible();
  await send(page, "New req from the data team.", "Job description");

  await expect(page).toHaveURL(/\/searches\/[^/]+$/);
  const mine = thread(page).getByRole("article", { name: /, you$/ });
  await expect(mine.getByRole("region", { name: "File: job-description.pdf" })).toContainText("2 pages");
  // FakeLLM's Planner only sees the description through the extracted text.
  await expect(thread(page).getByRole("article", { name: "Parley, Planner" })).toContainText(`Here's a plan for ${JOB_TITLE}.`);
  const card = planCard(page, JOB_TITLE);
  await expect(card.getByRole("region", { name: "Role", exact: true })).toContainText("$180k to $210k CAD");

  // After a reload the stored file card still shows the page count and opens to page 2's text.
  await page.reload();
  const file = thread(page).getByRole("region", { name: "File: job-description.pdf" });
  await expect(file).toContainText("2 pages");
  await expect(file).not.toContainText("Mentor two engineers on the data team.");
  await file.getByRole("button", { name: "Open" }).click();
  await expect(file).toContainText("Mentor two engineers on the data team.");
});

test("a file that isn't a PDF or text is refused, and an attachment can be removed", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/new");
  const uploads: string[] = [];
  page.on("request", (r) => r.url().endsWith("/api/files") && uploads.push(r.url()));
  await page.getByTestId("attach-input").setInputFiles(fileWith("description.docx", "not really a docx"));
  await expect(page.getByRole("alert")).toHaveText("description.docx isn't a PDF, CSV or text file. Attach a PDF, a .csv, a .txt or a .md file.");
  expect(uploads).toHaveLength(0);
  await page.getByRole("button", { name: "Remove description.docx" }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Send" })).toBeDisabled();

  await page.getByTestId("attach-input").setInputFiles(fileWith("notes.md", "Staff Data Engineer"));
  await expect(page.getByRole("list", { name: "Attached files" }).getByText("notes.md")).toBeVisible();
  await expect(page.getByRole("button", { name: "Send" })).toBeEnabled();
  await page.getByRole("button", { name: "Remove notes.md" }).click();
  await expect(page.getByRole("list", { name: "Attached files" })).toHaveCount(0);
});

test("a file the API can't read says why", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/new");
  // A PDF with no readable text: the API answers 422 unreadable_file.
  await page.getByTestId("attach-input").setInputFiles(fileWith("scan.pdf", "%PDF-1.4\nnot a real pdf"));
  await expect(page.getByRole("alert")).toContainText("scan.pdf couldn't be uploaded.");
});

test("when the search can't be created the description stays put", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/new");
  await page.route(
    (url) => url.pathname === "/api/searches",
    (route) => (route.request().method() === "POST" ? route.fulfill({ status: 500, contentType: "text/plain", body: "boom" }) : route.continue()),
  );
  const box = page.getByLabel("Job description");
  await box.fill(JOB_DESCRIPTION);
  await box.press("Enter");
  await expect(page.getByRole("alert")).toHaveText("The search couldn't be created. Try again.");
  await expect(page).toHaveURL(/\/new$/);
  await expect(box).toHaveValue(JOB_DESCRIPTION);
});

test("the new search is the recruiter's own", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new", "/new");
  await page.getByLabel("Job description").fill(JOB_DESCRIPTION);
  await page.getByLabel("Job description").press("Enter");
  await expect(planCard(page, JOB_TITLE)).toBeVisible();
  const list = await request.get(`${API_URL}/api/searches`, { headers: { Authorization: `Bearer ${account.token}` } });
  const searches = (await list.json()) as { title: string; status: string }[];
  expect(searches).toEqual([expect.objectContaining({ title: JOB_TITLE, status: "draft" })]);
});

/** Holds every request `matches` accepts until the returned function is called, then lets them
    reach the real API. */
async function hold(page: Page, matches: (url: URL, method: string) => boolean): Promise<() => void> {
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    async (route) => {
      if (!matches(new URL(route.request().url()), route.request().method())) return route.fallback();
      await held;
      await route.continue();
    },
  );
  return release;
}

test("while a file uploads it says Uploading, and Send and Enter wait for it", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/new");
  const release = await hold(page, (url, method) => url.pathname === "/api/files" && method === "POST");
  const created: string[] = [];
  page.on("request", (r) => r.method() === "POST" && new URL(r.url()).pathname === "/api/searches" && created.push(r.url()));

  await page.getByTestId("attach-input").setInputFiles(fileWith("staff-data-engineer.txt", JOB_DESCRIPTION));
  const attached = page.getByRole("list", { name: "Attached files" });
  await expect(attached.getByText("Uploading")).toBeVisible();
  const box = page.getByLabel("Job description");
  await box.fill("New req from the data team.");
  const sendButton = page.getByRole("button", { name: "Send" });
  await expect(sendButton).toBeDisabled();
  await box.press("Enter");
  await expect(page).toHaveURL(/\/new$/);
  await expect(box).toHaveValue("New req from the data team.");

  release();
  await expect(attached.getByText("1 page")).toBeVisible();
  await expect(attached.getByText("Uploading")).toHaveCount(0);
  await expect(sendButton).toBeEnabled();
  expect(created).toHaveLength(0);
  await box.press("Enter");
  await expect(page).toHaveURL(/\/searches\/[^/]+$/);
  await expect(planCard(page, JOB_TITLE)).toBeVisible();
});

test("while the search is being created Send waits and a second Enter does nothing", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/new");
  const release = await hold(page, (url, method) => url.pathname === "/api/searches" && method === "POST");
  const created: string[] = [];
  page.on("request", (r) => r.method() === "POST" && new URL(r.url()).pathname === "/api/searches" && created.push(r.url()));
  const box = page.getByLabel("Job description");
  await box.fill(JOB_DESCRIPTION);
  await box.press("Enter");
  await expect(page.getByRole("button", { name: "Send" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Attach a file" })).toBeDisabled();
  await expect(page).toHaveURL(/\/new$/);
  await box.press("Enter");
  expect(created).toHaveLength(1);

  release();
  await expect(page).toHaveURL(/\/searches\/[^/]+$/);
  await expect(planCard(page, JOB_TITLE)).toBeVisible();
  expect(created).toHaveLength(1);
});

test("About this search says it's loading until the search arrives", async ({ page, request }) => {
  const account = await newAccount(request, "drafting");
  const search = await firstSearch(request, account);
  const release = await hold(page, (url, method) => url.pathname === `/api/searches/${search.id}` && method === "GET");
  await openAs(page, account, `/searches/${search.id}`);
  await page.getByRole("button", { name: new RegExp(search.title) }).first().click();
  const panel = page.getByRole("complementary", { name: "About this search" });
  await expect(panel.getByText("Loading the search.")).toBeVisible();
  await expect(panel.getByRole("region", { name: "Objective" })).toHaveCount(0);

  release();
  await expect(panel.getByRole("region", { name: "Objective" })).toContainText("Hire one engineer to own the ledger and payouts services this quarter.");
  await expect(panel.getByText("Loading the search.")).toHaveCount(0);
});

/* Both themes on the real stack: the token backgrounds (plan 3.1) on New search and on a search
   thread with a notice and About this search open. */
const CARD_BG = { light: "rgb(255, 255, 255)", dark: "rgb(27, 28, 31)" } as const;
const PAGE_BG = { light: "rgb(255, 255, 255)", dark: "rgb(19, 20, 22)" } as const;
const INK = { light: "rgb(27, 27, 26)", dark: "rgb(236, 236, 238)" } as const;

function background(locator: Locator): Promise<string> {
  return locator.evaluate((el) => getComputedStyle(el).backgroundColor);
}

for (const scheme of ["light", "dark"] as const) {
  test(`New search follows a ${scheme} system theme`, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await signedInAt(page, request, "new", "/new");
    const box = page.getByLabel("Job description");
    await expect(box).toBeVisible();
    expect(await background(page.locator("body"))).toBe(PAGE_BG[scheme]);
    expect(await background(box.locator("xpath=ancestor::form[1]"))).toBe(CARD_BG[scheme]);
    await expect(page.getByRole("heading", { name: "New search", level: 1 })).toHaveCSS("color", INK[scheme]);
  });

  test(`a search thread, its cards and About this search follow a ${scheme} system theme`, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await signedInAt(page, request, "new", "/new");
    await page.getByTestId("attach-input").setInputFiles(fileWith("staff-data-engineer.txt", JOB_DESCRIPTION));
    const attached = page.getByRole("list", { name: "Attached files" });
    await expect(attached.getByText("staff-data-engineer.txt")).toBeVisible();
    // Enter is ignored while a file is still uploading, so wait for it to be ready.
    await expect(attached.getByText("1 page")).toBeVisible();
    await page.getByLabel("Job description").fill("New req from the data team.");
    await page.getByLabel("Job description").press("Enter");
    await expect(planCard(page, JOB_TITLE)).toBeVisible();
    const box = page.getByLabel("Message Parley");
    await send(page, "simulate an error please");
    const notice = thread(page).locator('[data-card="notice"]').first();
    await expect(notice).toBeVisible();
    await page.getByRole("button", { name: new RegExp(JOB_TITLE) }).first().click();
    const panel = page.getByRole("complementary", { name: "About this search" });
    await expect(panel.getByRole("region", { name: "Objective" })).toBeVisible();

    expect(await background(page.locator("body"))).toBe(PAGE_BG[scheme]);
    expect(await background(box.locator("xpath=ancestor::form[1]"))).toBe(CARD_BG[scheme]);
    expect(await background(notice)).toBe(CARD_BG[scheme]);
    expect(await background(planCard(page, JOB_TITLE))).toBe(CARD_BG[scheme]);
    expect(await background(thread(page).getByRole("region", { name: "File: staff-data-engineer.txt" }))).toBe(CARD_BG[scheme]);
    expect(await background(panel)).toBe(CARD_BG[scheme]);
    await expect(panel.getByRole("heading", { name: "About this search" })).toHaveCSS("color", INK[scheme]);
    await expect(thread(page).getByRole("article", { name: "Parley, Planner" }).first().locator("p").first()).toHaveCSS("color", INK[scheme]);
  });
}
