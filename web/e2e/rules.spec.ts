import { expect, test } from "@playwright/test";

import {
    apiAs,
    ok,
    connectGmail,
    eventually,
    newAccount,
    openAs,
    readyRecruiter,
    resolve,
    sourced,
} from "./helpers";
import { must } from "../src/test/must";

/* Ground rules (the recruiter's defaults and account-wide limits), the never-contact list, the
   record of recent decisions, and a Gmail connection that stops working, which shows in Needs
   you with its fix. */

test("Ground rules edits save: autonomy, target, answers and hand-off", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "drafting");
    await openAs(page, account, "/rules");
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();

    await page
        .getByRole("radiogroup", { name: "Autonomy" })
        .getByRole("radio", { name: /Autopilot/ })
        .click();
    await page.getByLabel("Keep about").fill("12");
    await page.getByRole("checkbox", { name: /Not now/ }).uncheck();
    await page.getByLabel("Hand-off rule 1").fill("asks about equity");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }).first(),
    ).toBeVisible();

    const rules = await ok(apiAs(request, account).GET("/api/settings"));
    expect(rules.autonomy).toBe("autopilot");
    expect(rules.target).toBe(12);
    expect(rules.answers).not.toContain("not_now");
    expect(rules.handoff[0]).toBe("asks about equity");

    // A reload shows what was saved.
    await page.reload();
    await expect(
        page
            .getByRole("radiogroup", { name: "Autonomy" })
            .getByRole("radio", { name: /Autopilot/ }),
    ).toHaveAttribute("aria-checked", "true");
    await expect(page.getByLabel("Keep about")).toHaveValue("12");
});

test("the never-contact list takes an address, shows opt-outs, and gives an address back", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "drafting");
    await openAs(page, account, "/rules");
    const card = page.getByRole("region", { name: "Never contact" });
    await card.getByLabel("Email address or LinkedIn profile URL").fill("someone@rival.example");
    await card.getByRole("button", { name: "Add to the list" }).click();
    const list = card.getByRole("list", { name: "Never contact" });
    await expect(list).toContainText("someone@rival.example");
    await expect
        .poll(async () =>
            (await ok(apiAs(request, account).GET("/api/never-contact"))).map((n) => n.email),
        )
        .toContain("someone@rival.example");

    await card.getByRole("button", { name: "Remove someone@rival.example" }).click();
    await expect(list.getByText("someone@rival.example")).toHaveCount(0);
    await expect
        .poll(async () => (await ok(apiAs(request, account).GET("/api/never-contact"))).length)
        .toBe(0);
});

test("recent decisions list what the recruiter approved and skipped", async ({ page, request }) => {
    test.slow();
    const { account, search } = await readyRecruiter(request, { target: 20 });
    const [one, two] = await sourced(request, account, search.id, 2);
    await resolve(request, account, must(one).id, "approve");
    await resolve(request, account, must(two).id, "skip");
    await openAs(page, account, "/rules");
    const decisions = page
        .getByRole("region", { name: "Recent decisions" })
        .getByRole("list", { name: "Decisions" });
    await expect(decisions).toContainText(must(one).person_name);
    await expect(decisions).toContainText(must(two).person_name);
});

test("Gmail that stops working shows in Needs you with Reconnect, which connects it again", async ({
    page,
    request,
}) => {
    test.slow();
    const account = await newAccount(request, "drafting");
    // The fake Gmail connects this grant, then refuses to read the mailbox with it, as Google does
    // with a revoked grant. The MailboxWorkflow marks the connection failed.
    await connectGmail(request, account, "fake-gmail-revoked");
    await eventually(
        () => ok(apiAs(request, account).GET("/api/connections")),
        (rows) => rows.some((c) => c.provider === "gmail" && c.status === "failed"),
        30_000,
        "Gmail marked failed",
    );

    await openAs(page, account, "/needs");
    await page.getByRole("tab", { name: /^Connections/ }).click();
    const card = page.getByRole("region", { name: "Gmail connection" });
    await expect(card).toContainText("Gmail stopped working");
    await expect(card).toContainText("Nothing sends until you reconnect.");

    // Reconnect goes through the (fake) consent screen and the real callback.
    await card.getByRole("button", { name: "Reconnect Gmail" }).click();
    await eventually(
        () => ok(apiAs(request, account).GET("/api/connections")),
        (rows) => rows.some((c) => c.provider === "gmail" && c.status === "ok"),
        30_000,
        "Gmail reconnected",
    );
    await page.goto("/needs");
    await expect(page.getByRole("region", { name: "Gmail connection" })).toHaveCount(0);
});
