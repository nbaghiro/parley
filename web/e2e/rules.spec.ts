import {
    expect,
    test,
    apiAs,
    ok,
    changeRules,
    connectGmail,
    eventually,
    newAccount,
    openAs,
    planCard,
    quietAroundNow,
    readyRecruiter,
    resolve,
    searchOf,
    searchesOf,
    sidebar,
    sourced,
} from "./helpers";

import { must } from "../src/test/helpers";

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
    await page.getByRole("button", { name: "Save changes" }).click();
    // The note appears beside the button at the foot of the page, where the recruiter is.
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }),
    ).toBeInViewport();
    await expect(page.getByRole("button", { name: "Save changes" })).toBeDisabled();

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

test("a new default autonomy on Ground rules shows on the plan of a search that follows it, without a reload", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "drafting");
    const [summary] = await searchesOf(request, account);
    const title = must(summary).title;
    await openAs(page, account, `/searches/${must(summary).id}?view=plan`);
    const autonomy = planCard(page, title)
        .last()
        .getByRole("region", { name: "Autonomy", exact: true });
    await expect(autonomy).toContainText("Your default");
    await expect(autonomy).toContainText("Approve intros");

    await sidebar(page).getByRole("link", { name: "Ground rules" }).click();
    await expect(
        page.getByText("Every search uses this unless its plan says otherwise"),
    ).toBeVisible();
    await page
        .getByRole("radiogroup", { name: "Autonomy" })
        .getByRole("radio", { name: /Autopilot/ })
        .click();
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }),
    ).toBeInViewport();

    await sidebar(page)
        .getByRole("navigation", { name: "Searches" })
        .getByRole("link", { name: title })
        .click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);
    await expect(autonomy).toContainText("Autopilot");
    await expect(autonomy).not.toContainText("Approve intros");
    await expect(page.getByText("Autopilot: you approve only exceptions")).toBeVisible();
});

test("the never-contact list takes an address and gives it back", async ({ page, request }) => {
    const account = await newAccount(request, "drafting");
    await openAs(page, account, "/rules");
    const card = page.getByRole("region", { name: "Never contact" });
    await card.getByLabel("Email address or LinkedIn profile URL").fill("someone@rival.example");
    await card.getByRole("button", { name: "Add to the list" }).click();
    const list = card.getByRole("list", { name: "Never contact" });
    await expect(list).toContainText("someone@rival.example");
    await expect(card.getByRole("status")).toHaveText(
        "someone@rival.example is on the list. Parley won't contact them, and anything waiting for them has stopped.",
    );
    await expect
        .poll(async () =>
            (await ok(apiAs(request, account).GET("/api/never-contact"))).map((n) => n.email),
        )
        .toContain("someone@rival.example");

    await card.getByRole("button", { name: "Remove someone@rival.example" }).click();
    await expect(list.getByText("someone@rival.example")).toHaveCount(0);
    await expect(card.getByRole("status")).toHaveText("someone@rival.example is off the list.");
    // The row that held Remove is gone, so focus goes to the input rather than the page.
    await expect(card.getByLabel("Email address or LinkedIn profile URL")).toBeFocused();
    await expect
        .poll(async () => (await ok(apiAs(request, account).GET("/api/never-contact"))).length)
        .toBe(0);
});

test("recent decisions list what the recruiter approved and skipped, eight at a time", async ({
    page,
    request,
}) => {
    test.slow();
    // A low fit line, so the first round proposes nine people or more.
    const { account, search } = await readyRecruiter(request, { target: 20, line: 50 });
    const asked = (await sourced(request, account, search.id, 9)).slice(0, 9);
    const [oldest, ...rest] = asked;
    await resolve(request, account, must(oldest).id, "approve");
    for (const d of rest) await resolve(request, account, d.id, "skip");
    await openAs(page, account, "/rules");
    const recent = page.getByRole("region", { name: "Recent decisions" });
    const decisions = recent.getByRole("list", { name: "Decisions" });
    await expect(decisions.getByRole("listitem")).toHaveCount(8);
    await expect(decisions).toContainText(must(rest.at(-1)).person_name);
    await expect(decisions).not.toContainText(must(oldest).person_name);

    await recent.getByRole("button", { name: "Show older" }).click();
    await expect(decisions.getByRole("listitem")).toHaveCount(9);
    await expect(decisions).toContainText(must(oldest).person_name);
    await expect(recent.getByRole("button", { name: "Show older" })).toHaveCount(0);
});

test("the sequence and hand-off rules change in Ground rules, and a search on the defaults runs them", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "drafting");
    await openAs(page, account, "/rules");

    // The default sequence is Intro, Follow-up on day 3 and a LinkedIn note on day 7.
    await page.getByRole("button", { name: "Remove step 3" }).click();
    await page.getByLabel("Day for step 2").fill("4");
    await page.getByLabel("Channel for step 2").selectOption({ label: "LinkedIn InMail" });
    await page.getByRole("button", { name: "Add step" }).click();
    await expect(page.getByLabel("Day for step 3")).toHaveValue("7");
    await page.getByLabel("Label for step 3").fill("Last check-in");

    await expect(page.getByLabel("Hand-off rule 1")).toHaveValue("asks about pay");
    await page
        .getByLabel("Hand-off rule 1")
        .locator("xpath=..")
        .getByRole("button", { name: "Remove" })
        .click();
    await expect(page.getByLabel("Hand-off rule 1")).toHaveValue("asks about visas or terms");
    await page.getByLabel("New hand-off rule").fill("asks about equity");
    await page.getByRole("button", { name: "Add", exact: true }).click();
    await expect(page.getByLabel("Hand-off rule 3")).toHaveValue("asks about equity");
    await expect(page.getByText("You have unsaved changes.")).toBeVisible();
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your rules are saved." }).first(),
    ).toBeVisible();

    const rules = await ok(apiAs(request, account).GET("/api/settings"));
    expect(rules.sequence).toEqual([
        { day: 0, channel: "email", label: "Intro", inmail: false },
        { day: 4, channel: "linkedin", label: "Follow-up", inmail: true },
        { day: 7, channel: "email", label: "Last check-in", inmail: false },
    ]);
    expect(rules.handoff).toEqual([
        "asks about visas or terms",
        "asks to speak to a person",
        "asks about equity",
    ]);

    await page.reload();
    await expect(page.getByLabel("Channel for step 2")).toHaveValue("inmail");
    await expect(page.getByLabel("Label for step 3")).toHaveValue("Last check-in");
    await expect(page.getByLabel("Hand-off rule 3")).toHaveValue("asks about equity");

    // The drafting search sets neither, so its plan runs on the new defaults.
    const [search] = await ok(apiAs(request, account).GET("/api/searches"));
    expect((await searchOf(request, account, must(search).id)).effective.handoff).toEqual(
        rules.handoff,
    );
    await page.goto(`/searches/${must(search).id}?view=plan`);
    const card = planCard(page, must(search).title);
    const sequence = card.getByRole("region", { name: "Sequence", exact: true });
    await expect(sequence).toContainText("Your default");
    await expect(sequence).toContainText("Day 4");
    await expect(sequence).toContainText("Last check-in");
    const handoff = card.getByRole("region", { name: "Hand off when", exact: true });
    await expect(handoff).toContainText("asks about equity");
    await expect(handoff).not.toContainText("asks about pay");
});

test("the time zone sets when quiet hours are, and the note says so once it's saved", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "drafting");
    // Quiet from an hour ago to an hour from now in Toronto.
    await changeRules(request, account, (r) => ({ ...r, quiet_hours: quietAroundNow() }));
    await openAs(page, account, "/rules");
    const zone = page.getByLabel("Time zone");
    await expect(zone).toHaveValue("America/Toronto");
    await expect(page.getByTestId("quiet-now")).toContainText(
        "It's quiet hours now, so approved emails wait until",
    );

    // The same hours in Honolulu, five or six hours behind, are hours away.
    await zone.selectOption({ label: "Hawaii" });
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(page.getByTestId("quiet-now")).toHaveText("It isn't quiet hours now.");
    expect((await ok(apiAs(request, account).GET("/api/settings"))).quiet_hours.tz).toBe(
        "Pacific/Honolulu",
    );
    await page.reload();
    await expect(page.getByLabel("Time zone")).toHaveValue("Pacific/Honolulu");
    await expect(page.getByTestId("quiet-now")).toHaveText("It isn't quiet hours now.");
});

test("Connect Gmail on Ground rules comes back to Ground rules, connected", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "drafting");
    await openAs(page, account, "/rules");
    const gmail = page.getByRole("region", { name: "Gmail" });
    await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
    const start = page.waitForResponse((r) => r.url().includes("/api/connections/gmail/start"));
    await gmail.getByRole("button", { name: "Connect Gmail" }).click();
    expect(new URL((await start).url()).searchParams.get("return_to")).toBe("/rules");

    await expect(page).toHaveURL(/\/rules$/, { timeout: 15_000 });
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
    const back = page.getByRole("region", { name: "Gmail" });
    await expect(back.getByRole("status")).toHaveText(
        "Gmail is connected. Approved emails send from it, and Parley reads replies to them.",
    );
    await expect(back.getByTestId("gmail-status")).toHaveText(/^Connected/);
    expect(
        (await ok(apiAs(request, account).GET("/api/connections"))).find(
            (c) => c.provider === "gmail",
        )?.status,
    ).toBe("ok");
});

test("an unsaved autonomy choice stays in view and is asked about before leaving Ground rules", async ({
    page,
    request,
}) => {
    const account = await newAccount(request, "drafting");
    const before = (await ok(apiAs(request, account).GET("/api/settings"))).autonomy;
    await openAs(page, account, "/rules");
    const everything = page
        .getByRole("radiogroup", { name: "Autonomy" })
        .getByRole("radio", { name: /Review everything/ });
    await everything.click();
    // The save bar follows the recruiter down the page while the choice is unsaved.
    await expect(page.getByText("You have unsaved changes.")).toBeInViewport();
    await expect(page.getByRole("button", { name: "Save changes" })).toBeInViewport();
    const leaveDialog = page.getByRole("alertdialog", {
        name: "Leave without saving your changes?",
    });

    await sidebar(page).getByRole("link", { name: "Today" }).click();
    await expect(leaveDialog).toBeVisible();
    await leaveDialog.getByRole("button", { name: "Stay" }).click();
    await expect(leaveDialog).toHaveCount(0);
    await expect(page).toHaveURL(/\/rules$/);
    await expect(everything).toBeChecked();

    const gmail = page.getByRole("region", { name: "Gmail" });
    await gmail.getByRole("button", { name: "Connect Gmail" }).click();
    await expect(leaveDialog).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(leaveDialog).toHaveCount(0);
    await expect(everything).toBeChecked();
    await expect(gmail.getByRole("button", { name: "Connect Gmail" })).toBeEnabled();

    await sidebar(page).getByRole("link", { name: "Today" }).click();
    await leaveDialog.getByRole("button", { name: "Leave" }).click();
    await expect(page).toHaveURL(/\/$/);
    expect((await ok(apiAs(request, account).GET("/api/settings"))).autonomy).toBe(before);
    await sidebar(page).getByRole("link", { name: "Ground rules" }).click();
    await expect(everything).not.toBeChecked();

    // Leave before Connect Gmail goes to Google and comes back, with the choice dropped.
    await everything.click();
    await gmail.getByRole("button", { name: "Connect Gmail" }).click();
    await leaveDialog.getByRole("button", { name: "Leave" }).click();
    await expect(page).toHaveURL(/\/rules$/, { timeout: 15_000 });
    await expect(
        page.getByRole("region", { name: "Gmail" }).getByTestId("gmail-status"),
    ).toHaveText(/^Connected/);
    await expect(everything).not.toBeChecked();
    expect((await ok(apiAs(request, account).GET("/api/settings"))).autonomy).toBe(before);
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
