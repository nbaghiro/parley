import { expect, test, type Page } from "@playwright/test";

import { apiGet, candidateId, eventually, messagesOf, newAccount, openAs, stageOf, thread, type SearchSummary } from "./helpers";

/* The M4 demo on the real stack: an approved candidate gets an intro from the recruiter's Gmail
   with the footer and an unsubscribe link, and following the link blocks the address. The fake
   Gmail keeps what it was given; GET /api/dev/outbox (dev issuer only) shows each sent email as
   rendered, so the spec can follow the link a candidate would click. */

type Outbox = { message_id: string; candidate_id: string; to: string; sender: string; subject: string; text: string; unsubscribe_url: string }[];
type BlockRow = { value: string; reason: string };

/* The page's own colours (api/app/routes/unsubscribe.py), light and dark, as computed styles. */
const SCHEMES = {
  light: { background: "rgb(255, 255, 255)", text: "rgb(27, 27, 26)", muted: "rgb(107, 107, 104)" },
  dark: { background: "rgb(19, 20, 22)", text: "rgb(236, 236, 238)", muted: "rgb(161, 163, 169)" },
} as const;

async function expectScheme(page: Page, scheme: keyof typeof SCHEMES): Promise<void> {
  const colours = await page.evaluate(() => {
    const body = getComputedStyle(document.body);
    return { background: body.backgroundColor, text: body.color, muted: getComputedStyle(document.querySelector("p")!).color };
  });
  expect(colours).toEqual(SCHEMES[scheme]);
}

/** At phone width (390px, where most people open it from a mail app) nothing scrolls sideways. */
async function expectFitsAPhone(page: Page): Promise<void> {
  await page.setViewportSize({ width: 390, height: 844 });
  const widths = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }));
  expect(widths.scroll).toBeLessThanOrEqual(widths.client);
}

const INVALID = "This unsubscribe link isn't valid. To stop hearing from the recruiter, reply to their email and ask them to stop.";

test("an intro goes out with the footer and an unsubscribe link, and following it blocks the address", async ({ page, request }) => {
  const account = await newAccount(request, "outreach");
  const search = (await apiGet<SearchSummary[]>(request, account, "/api/searches")).find((s) => s.status === "live")!;
  const daniel = await candidateId(request, account, search.id, "Daniel Reyes");
  await openAs(page, account, `/searches/${search.id}`);

  const card = thread(page).getByRole("region", { name: "Intro email to Daniel Reyes" });
  await card.getByRole("button", { name: "Approve and send" }).click();
  await expect(card.getByTestId("draft-status")).toHaveText(/^Approved\./);

  const outbox = await eventually(
    () => apiGet<Outbox>(request, account, "/api/dev/outbox"),
    (rows) => rows.some((r) => r.candidate_id === daniel),
  );
  const email = outbox.find((r) => r.candidate_id === daniel)!;
  expect(email).toMatchObject({ to: "daniel.reyes@brightledger.example", sender: account.email, subject: "Senior Backend Engineer, Payments at Northwind" });
  // The footer from Settings (CAN-SPAM and CASL) and the link are in the body.
  expect(email.text).toContain("Brooks Talent");
  expect(email.text).toContain("80 Spadina Ave, Toronto ON");
  expect(email.text).toContain(email.unsubscribe_url);

  // The candidate follows the link, signed out, in their own browser: once in a light scheme and
  // again in a dark one. Following it again says the same and changes nothing.
  const candidate = await page.context().browser()!.newPage();
  for (const scheme of ["light", "dark"] as const) {
    await candidate.emulateMedia({ colorScheme: scheme });
    const response = await candidate.goto(email.unsubscribe_url);
    expect(response?.status()).toBe(200);
    await expect(candidate.getByRole("heading", { name: "You're unsubscribed" })).toBeVisible();
    await expect(candidate.getByText("won't email daniel.reyes@brightledger.example again.")).toBeVisible();
    await expectScheme(candidate, scheme);
  }
  await expectFitsAPhone(candidate);
  await expect(candidate.getByRole("heading", { name: "You're unsubscribed" })).toBeVisible();
  await candidate.close();

  const blocks = await apiGet<BlockRow[]>(request, account, "/api/blocks");
  expect(blocks.filter((b) => b.value === "daniel.reyes@brightledger.example")).toEqual([expect.objectContaining({ reason: "opt_out" })]);
  expect(await stageOf(request, account, daniel)).toBe("declined");
  // Nothing more waits to go to him.
  await eventually(
    () => messagesOf(request, account, daniel),
    (rows) => !rows.some((m) => m.status === "draft" || m.status === "approved"),
  );

  // The recruiter sees the address on Never contact, where it stays.
  await page.goto("/settings");
  const list = page.getByRole("region", { name: "Never contact" });
  const row = list.getByRole("listitem").filter({ hasText: "daniel.reyes@brightledger.example" });
  await expect(row).toContainText("Unsubscribed");
  await expect(row).toContainText("Stays on the list");
  await expect(list.getByRole("button", { name: "Remove daniel.reyes@brightledger.example" })).toHaveCount(0);
});

for (const scheme of ["light", "dark"] as const) {
  test(`a broken unsubscribe link says so, with a 400, in a ${scheme} scheme`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    const response = await page.goto("/u/not-a-real-token");
    expect(response?.status()).toBe(400);
    await expect(page.getByRole("heading", { name: "Link not valid" })).toBeVisible();
    await expect(page.locator("p")).toHaveText(INVALID);
    await expectScheme(page, scheme);
  });
}

test("a broken unsubscribe link fits a phone", async ({ page }) => {
  await page.goto("/u/not-a-real-token");
  await expectFitsAPhone(page);
  await expect(page.locator("p")).toHaveText(INVALID);
});
