import type { Page } from "@playwright/test";

import {
    expect,
    test,
    apiAs,
    ok,
    candidateRow,
    contactedCandidate,
    eventually,
    messagesOf,
    openAs,
    sentTo,
} from "./helpers";
import { must } from "../src/test/must";

/* Unsubscribing on the real stack: an approved person gets an intro from the recruiter's Gmail
   with the footer and an unsubscribe link, and following the link puts them on never contact. The fake
   Gmail keeps what it was given, and GET /api/dev/gmail/sent (dev issuer only) reads it back, so
   the spec follows the link from the email a candidate would get. */

/* The page's own colours (api/app/routes/unsubscribe.py), light and dark, as computed styles. */
const SCHEMES = {
    light: {
        background: "rgb(255, 255, 255)",
        text: "rgb(27, 27, 26)",
        muted: "rgb(107, 107, 104)",
    },
    dark: {
        background: "rgb(19, 20, 22)",
        text: "rgb(236, 236, 238)",
        muted: "rgb(161, 163, 169)",
    },
} as const;

async function expectScheme(page: Page, scheme: keyof typeof SCHEMES): Promise<void> {
    const colours = await page.evaluate(() => {
        const body = getComputedStyle(document.body);
        const muted = document.querySelector("p");
        if (!muted) throw new Error("no paragraph on the page");
        return {
            background: body.backgroundColor,
            text: body.color,
            muted: getComputedStyle(muted).color,
        };
    });
    expect(colours).toEqual(SCHEMES[scheme]);
}

/** At phone width (390px, where most people open it from a mail app) nothing scrolls sideways. */
async function expectFitsAPhone(page: Page): Promise<void> {
    await page.setViewportSize({ width: 390, height: 844 });
    const widths = await page.evaluate(() => ({
        scroll: document.documentElement.scrollWidth,
        client: document.documentElement.clientWidth,
    }));
    expect(widths.scroll).toBeLessThanOrEqual(widths.client);
}

const INVALID =
    "This unsubscribe link isn't valid. To stop hearing from the recruiter, reply to their email and ask them to stop.";

test("an intro goes out with the footer and an unsubscribe link, and following it puts the person on never contact", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId, personId } = await contactedCandidate(request);
    const [email] = await sentTo(request, account, candidateId);
    expect(must(email).sender).toBe(account.email);
    // The footer from Settings (CAN-SPAM and CASL) and the link are in the body.
    expect(must(email).text).toContain("Jordan Reyes, Talent at Northwind");
    expect(must(email).text).toContain("200 King St W, Toronto ON");
    // The List-Unsubscribe header carries the same link, with one-click unsubscribe.
    const link = must(must(email).unsubscribe_url, "the List-Unsubscribe header");
    expect(must(email).text).toContain(link);
    expect(must(email).one_click).toBe(true);

    // The candidate follows the link, signed out, in their own browser: once in a light scheme and
    // again in a dark one. Following it again says the same and changes nothing.
    const candidate = await must(page.context().browser()).newPage();
    for (const scheme of ["light", "dark"] as const) {
        await candidate.emulateMedia({ colorScheme: scheme });
        const response = await candidate.goto(link);
        expect(response?.status()).toBe(200);
        await expect(candidate.getByRole("heading", { name: "You're unsubscribed" })).toBeVisible();
        await expect(candidate.getByText(`won't email ${must(email).to} again.`)).toBeVisible();
        await expectScheme(candidate, scheme);
    }
    await expectFitsAPhone(candidate);
    await candidate.close();

    const list = await ok(apiAs(request, account).GET("/api/never-contact"));
    expect(list.filter((n) => n.person_id === personId)).toEqual([
        expect.objectContaining({ reason: "opted_out" }),
    ]);
    expect((await candidateRow(request, account, search.id, candidateId)).do_not_contact).toBe(
        "opted_out",
    );
    // Nothing more waits to go to them.
    await eventually(
        () => messagesOf(request, account, candidateId),
        (rows) => !rows.some((m) => m.status === "draft" || m.status === "approved"),
    );

    // The recruiter sees the address on Never contact, where it stays.
    await openAs(page, account, "/rules");
    const never = page.getByRole("region", { name: "Never contact" });
    const row = never.getByRole("listitem").filter({ hasText: must(email).to });
    await expect(row).toContainText("Unsubscribed");
    await expect(never.getByRole("button", { name: `Remove ${must(email).to}` })).toHaveCount(0);
});

for (const scheme of ["light", "dark"] as const) {
    test(`a broken unsubscribe link says so, with a 400, in a ${scheme} scheme`, async ({
        page,
    }) => {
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
