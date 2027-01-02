import type { APIRequestContext, Page } from "@playwright/test";

import { shortDate } from "../src/lib/api/billing";
import { expect, test, apiAs, ok, sidebar, signedInAt, type SeededAccount } from "./helpers";

/* Billing on the real stack, against the fake Stripe (FAKE_PROVIDERS): Choose monthly goes to
   the fake Checkout page, which pays with a test card, posts Stripe's signed webhooks to the API
   and comes back to Settings; Manage billing opens the fake Customer Portal, whose Cancel plan
   and "End the period now" send the events Stripe would. The trial clock moves through
   PUT /api/dev/trial. */

function billing(page: Page) {
    return page.getByRole("region", { name: "Billing" });
}

async function moveTrial(request: APIRequestContext, account: SeededAccount, days: number) {
    await ok(apiAs(request, account).PUT("/api/dev/trial", { body: { ends_in_days: days } }));
}

async function timeZone(request: APIRequestContext, account: SeededAccount): Promise<string> {
    return (await ok(apiAs(request, account).GET("/api/settings"))).quiet_hours.tz;
}

function monthFromNow(): string {
    const at = new Date();
    at.setMonth(at.getMonth() + 1);
    return at.toISOString();
}

async function payMonthly(page: Page) {
    await billing(page).getByRole("button", { name: "Choose monthly" }).click();
    await expect(page.getByRole("heading", { name: "Subscribe to Parley, monthly" })).toBeVisible();
    await page.getByRole("button", { name: "Pay with test card" }).click();
    await expect(page).toHaveURL(/\/settings$/);
}

test("a new account sees its trial in Settings, and choosing monthly keeps the rest of it", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new", "/settings");
    const tz = await timeZone(request, account);
    await expect(billing(page).getByTestId("billing-state")).toHaveText("Trial, 14 days left");
    await expect(page.getByTestId("billing-note")).toHaveCount(0);

    await billing(page).getByRole("button", { name: "Choose monthly" }).click();
    await expect(page.getByText(/^Nothing is charged today\./)).toBeVisible();
    await page.getByRole("button", { name: "Pay with test card" }).click();
    await expect(page).toHaveURL(/\/settings$/);
    const me = await ok(apiAs(request, account).GET("/api/me"));
    await expect(billing(page).getByTestId("billing-state")).toHaveText(
        `Monthly, first payment ${shortDate(me.user.billing.trial_ends_at, tz)}`,
    );
    await expect(billing(page).getByRole("button", { name: "Choose monthly" })).toHaveCount(0);
    await expect(billing(page).getByRole("button", { name: "Manage billing" })).toBeVisible();
});

test("a recruiter pays monthly near the trial's end, sees the renewal date, then cancels in the portal", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new");
    const tz = await timeZone(request, account);
    await moveTrial(request, account, 2);
    await page.goto("/");
    await expect(page.getByTestId("billing-note")).toHaveText(
        "Your trial ends in 2 days. Choose a plan.",
    );
    await page.getByTestId("billing-note").getByRole("link", { name: "Choose a plan" }).click();
    await expect(billing(page).getByTestId("billing-state")).toHaveText("Trial, 2 days left");

    await payMonthly(page);
    const renews = shortDate(monthFromNow(), tz);
    await expect(billing(page).getByTestId("billing-state")).toHaveText(
        `Monthly, renews ${renews}`,
    );

    await billing(page).getByRole("button", { name: "Manage billing" }).click();
    await page.getByRole("button", { name: "Cancel plan" }).click();
    await expect(page.getByText(/Your plan cancels on/)).toBeVisible();
    await page.getByRole("link", { name: "Return to Parley" }).click();
    await expect(page).toHaveURL(/\/settings$/);
    await expect(billing(page).getByTestId("billing-state")).toHaveText(`Cancels ${renews}`);
    await expect(billing(page).getByTestId("billing-detail")).toHaveText(
        "Your monthly plan stays on until then, and you won't be charged again.",
    );

    await billing(page).getByRole("button", { name: "Manage billing" }).click();
    await page.getByRole("button", { name: "End the period now" }).click();
    await page.getByRole("link", { name: "Return to Parley" }).click();
    await expect(billing(page).getByTestId("billing-state")).toHaveText("Your plan has ended");
});

test("a trial that ended pauses the searches and says so, and choosing a plan lifts it", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "started");
    const [search] = await ok(apiAs(request, account).GET("/api/searches"));
    if (!search) throw new Error("the started account has no search");
    const searchLink = sidebar(page).getByRole("link", { name: search.title });
    await expect(searchLink).toContainText("Running");

    await moveTrial(request, account, -1);
    await page.reload();
    const note = page.getByTestId("billing-note");
    await expect(note).toHaveText(
        "Your trial has ended, so your searches are paused and nothing is sent. Choose a plan in Settings.",
    );
    await expect(searchLink).toContainText("Paused");
    await expect(page.getByTestId("paused-note")).toHaveCount(0);

    await sidebar(page).getByRole("link", { name: "Ground rules" }).click();
    const pause = page.getByRole("region", { name: "Pause everything" });
    await expect(pause.getByTestId("pause-state")).toHaveText(
        "Everything is paused because your trial or plan has ended. Choose a plan in Settings to carry on.",
    );
    await expect(pause.getByRole("button", { name: "Resume everything" })).toHaveCount(0);

    await note.getByRole("link", { name: "Choose a plan in Settings" }).click();
    await expect(billing(page).getByTestId("billing-state")).toHaveText("Your trial has ended");
    await expect(note).toHaveCount(0);
    await payMonthly(page);
    const renews = shortDate(monthFromNow(), await timeZone(request, account));
    await expect(billing(page).getByTestId("billing-state")).toHaveText(
        `Monthly, renews ${renews}`,
    );
    await expect(page.getByTestId("billing-note")).toHaveCount(0);
    await expect(searchLink).toContainText("Running");
});

test("a refund shows in Settings, and a dispute lost ends the plan without a word about it", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new");
    const tz = await timeZone(request, account);
    await moveTrial(request, account, 2);
    await page.goto("/settings");
    await payMonthly(page);
    const renews = `Monthly, renews ${shortDate(monthFromNow(), tz)}`;
    await expect(billing(page).getByTestId("billing-state")).toHaveText(renews);
    await expect(billing(page).getByTestId("billing-refund")).toHaveCount(0);

    await billing(page).getByRole("button", { name: "Manage billing" }).click();
    await page.getByRole("button", { name: "Refund the last payment" }).click();
    await page.getByRole("link", { name: "Return to Parley" }).click();
    await expect(billing(page).getByTestId("billing-refund")).toHaveText(
        `Refunded $99 on ${shortDate(new Date().toISOString(), tz)}.`,
    );
    await expect(billing(page).getByTestId("billing-state")).toHaveText(renews);

    await billing(page).getByRole("button", { name: "Manage billing" }).click();
    await page.getByRole("button", { name: "Open a dispute" }).click();
    await page.getByRole("button", { name: "Dispute lost" }).click();
    await expect(page.getByRole("heading", { name: "No current plan" })).toBeVisible();
    await page.getByRole("link", { name: "Return to Parley" }).click();
    await expect(billing(page).getByTestId("billing-state")).toHaveText("Your plan has ended");
    await expect(billing(page)).not.toContainText(/dispute/i);
});
