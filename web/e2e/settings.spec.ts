import {
    expect,
    test,
    apiAs,
    followSystemTheme,
    jsonObject,
    ok,
    searchesOf,
    sidebar,
    signedInAt,
} from "./helpers";

/* Settings on the real stack: the footer and the summary time save through PUT /api/settings
   and come back after a reload, invalid values are refused with a reason under each field, the
   account shows the email from the token, and the theme switch overrides the system. What Parley
   may do on its own is on Ground rules (rules.spec.ts). */

test("the footer and the summary time save, and Ground rules' fields are left as they were", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new", "/settings");
    await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
    await expect(page.getByLabel("Send at most")).toHaveCount(0);
    const save = page.getByRole("button", { name: "Save changes" }).first();
    await expect(save).toBeDisabled();
    const before = await ok(apiAs(request, account).GET("/api/settings"));

    await page.getByLabel("Name", { exact: true }).fill("Avery C. Chen");
    await page.getByLabel("Postal address").fill("100 King St W, Toronto ON");
    await page.getByLabel("Write my summary of the day at").fill("06:45");
    await expect(page.getByText("You have unsaved changes.")).toBeVisible();
    await save.click();
    // The note appears beside the button at the foot of the page, where the recruiter is.
    await expect(
        page.getByRole("status").filter({ hasText: "Your settings are saved." }),
    ).toBeInViewport();
    await expect(save).toBeDisabled();

    await page.reload();
    await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Avery C. Chen");
    await expect(page.getByLabel("Postal address")).toHaveValue("100 King St W, Toronto ON");
    await expect(page.getByLabel("Write my summary of the day at")).toHaveValue("06:45");
    const after = await ok(apiAs(request, account).GET("/api/settings"));
    expect(after).toMatchObject({
        autonomy: before.autonomy,
        daily_limit: before.daily_limit,
        handoff: before.handoff,
        brief_at: "06:45",
    });

    // Today's top bar names the new time and links back here.
    await page.getByRole("link", { name: "Today", exact: true }).first().click();
    await page.getByRole("link", { name: "Daily at 6:45 AM" }).click();
    await expect(page).toHaveURL(/\/settings$/);
});

test("leaving Settings with an unsaved footer asks first: Stay keeps the edit, Leave drops it", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new", "/settings");
    const address = page.getByLabel("Postal address");
    await address.fill("100 King St W, Toronto ON");
    await expect(page.getByText("You have unsaved changes.")).toBeInViewport();
    const leaveDialog = page.getByRole("alertdialog", {
        name: "Leave without saving your changes?",
    });

    await sidebar(page).getByRole("link", { name: "Today" }).click();
    await expect(leaveDialog).toBeVisible();
    await expect(leaveDialog.getByRole("button", { name: "Stay" })).toBeFocused();
    await leaveDialog.getByRole("button", { name: "Stay" }).click();
    await expect(page).toHaveURL(/\/settings$/);
    await expect(address).toHaveValue("100 King St W, Toronto ON");

    // Closing or reloading the tab is the browser's own question.
    const asked = page.waitForEvent("dialog");
    const reload = page.reload();
    const dialog = await asked;
    expect(dialog.type()).toBe("beforeunload");
    await dialog.accept();
    await reload;
    await expect(address).toHaveValue("");

    await address.fill("100 King St W, Toronto ON");
    await sidebar(page).getByRole("link", { name: "Today" }).click();
    await leaveDialog.getByRole("button", { name: "Leave" }).click();
    await expect(page).toHaveURL(/\/$/);
    expect((await ok(apiAs(request, account).GET("/api/settings"))).footer.address).toBe("");
    await sidebar(page).getByRole("link", { name: "Settings" }).click();
    await expect(address).toHaveValue("");
});

test("a footer edit that only adds spaces leaves Save changes disabled", async ({
    page,
    request,
}) => {
    await signedInAt(page, request, "new", "/settings");
    const name = page.getByLabel("Name", { exact: true });
    await expect(name).toHaveValue(/\S/);
    await name.fill(`${await name.inputValue()}  `);
    await expect(name).toHaveValue(/\S {2}$/);
    await expect(page.getByText("You have unsaved changes.")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Save changes" }).first()).toBeDisabled();
});

test("a save on Settings in an older tab keeps the daily limit Ground rules saved in another", async ({
    page,
    context,
    request,
}) => {
    const account = await signedInAt(page, request, "new", "/settings");
    await expect(page.getByLabel("Postal address")).toBeVisible();

    const rules = await context.newPage();
    await rules.goto("/rules");
    await rules.getByLabel("Send at most").fill("12");
    await rules.getByRole("button", { name: "Save changes" }).click();
    await expect(
        rules.getByRole("status").filter({ hasText: "Your rules are saved." }),
    ).toBeVisible();

    await page.getByLabel("Postal address").fill("100 King St W, Toronto ON");
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your settings are saved." }),
    ).toBeVisible();

    await rules.reload();
    await expect(rules.getByLabel("Send at most")).toHaveValue("12");
    const saved = await ok(apiAs(request, account).GET("/api/settings"));
    expect(saved.daily_limit).toBe(12);
    expect(saved.footer.address).toBe("100 King St W, Toronto ON");
});

test("an empty footer name and a summary time that isn't a time are refused in the browser", async ({
    page,
    request,
}) => {
    await signedInAt(page, request, "new", "/settings");
    const puts: string[] = [];
    page.on("request", (r) => {
        if (new URL(r.url()).pathname === "/api/settings" && r.method() === "PUT")
            puts.push(r.url());
    });
    await page.getByLabel("Name", { exact: true }).fill("   ");
    await page.getByLabel("Write my summary of the day at").fill("7am");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    await expect(
        page.getByRole("alert").filter({ hasText: "Some settings need a fix" }),
    ).toBeInViewport();
    await expect(page.getByText("Add the name your emails are signed with.")).toBeVisible();
    await expect(page.getByText("Use a time like 07:00.")).toBeVisible();
    expect(puts).toHaveLength(0);
});

test("Settings points to Ground rules for what Parley may do on its own", async ({
    page,
    request,
}) => {
    await signedInAt(page, request, "new", "/settings");
    await page.getByRole("main").getByRole("link", { name: "Ground rules", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Ground rules", level: 1 })).toBeVisible();
});

test("the account shows the address from sign-in and links to changing the password and back", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "active", "/settings");
    await expect(page.getByTestId("account-email")).toHaveText(account.email);
    await expect(page.getByLabel(/password/i)).toHaveCount(0);
    await page.getByRole("link", { name: "Change your password" }).click();
    await expect(page.getByRole("heading", { name: "Change your password" })).toBeVisible();
    await expect(
        page.getByText("We'll send a code to your email, then you can choose a new password."),
    ).toBeVisible();
    await expect(page.getByLabel("Email", { exact: true })).toHaveValue(account.email);
    await expect(page.getByRole("link", { name: "Back to sign in" })).toHaveCount(0);
    await page.getByRole("button", { name: "Email me a code" }).click();
    await expect(page.getByRole("button", { name: "Set new password" })).toBeVisible();
    await page.getByRole("link", { name: "Back to Settings" }).click();
    await expect(page).toHaveURL(/\/settings$/);
    await expect(page.getByTestId("account-email")).toHaveText(account.email);
});

test("signing out from Settings returns to sign in", async ({ page, request }) => {
    await signedInAt(page, request, "new", "/settings");
    await page.getByRole("main").getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/signin$/);
});

test("Cancel on Delete account closes it and leaves the account as it was", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "active");
    await sidebar(page).getByRole("link", { name: "Settings" }).click();
    const main = page.getByRole("main");
    await main.getByRole("button", { name: "Delete account" }).click();
    const confirm = page.getByLabel(`Type ${account.email} to confirm`);
    await expect(confirm).toBeFocused();
    const remove = main.getByRole("button", { name: "Delete my account" });
    await expect(remove).toBeDisabled();
    await confirm.fill(account.email);
    await expect(remove).toBeEnabled();
    await main.getByRole("button", { name: "Cancel" }).click();
    await expect(confirm).toHaveCount(0);
    const open = main.getByRole("button", { name: "Delete account" });
    await expect(open).toBeFocused();

    // From the keyboard: Enter opens it, and Escape closes it with focus back on the button.
    await page.keyboard.press("Enter");
    await expect(confirm).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(confirm).toHaveCount(0);
    await expect(open).toBeFocused();

    // Opened again, the address has to be typed again.
    await main.getByRole("button", { name: "Delete account" }).click();
    await expect(page.getByLabel(`Type ${account.email} to confirm`)).toHaveValue("");
    await main.getByRole("button", { name: "Cancel" }).click();

    const me = await ok(apiAs(request, account).GET("/api/me"));
    expect(me.user.email).toBe(account.email);
    expect(await searchesOf(request, account)).not.toHaveLength(0);
    await page.reload();
    await expect(page.getByTestId("account-email")).toHaveText(account.email);
});

test("with no theme picked the app stays light under a dark system, like the public site", async ({
    page,
    request,
}) => {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await signedInAt(page, request, "new", "/settings");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await expect(page.getByRole("button", { name: "Light" })).toHaveAttribute(
        "aria-pressed",
        "true",
    );
});

test("the theme switch overrides the system and is remembered", async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: "light" });
    await signedInAt(page, request, "new", "/settings");
    await page.getByRole("button", { name: "Dark" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await page.getByRole("button", { name: "Light" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await page.emulateMedia({ colorScheme: "dark" });
    await page.getByRole("button", { name: "System" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});

test("a save the server fails says so on Settings and keeps the footer edit", async ({
    page,
    request,
}) => {
    const account = await signedInAt(page, request, "new", "/settings");
    // A server error is the one answer the real API won't give on demand, so the first PUT fails
    // here and the second goes through to the real API.
    let fail = true;
    await page.route("**/api/settings", async (route) => {
        if (route.request().method() === "PUT" && fail) {
            fail = false;
            return route.fulfill({
                status: 500,
                contentType: "text/plain",
                body: "Internal Server Error",
            });
        }
        return route.continue();
    });
    await page.getByLabel("Postal address").fill("200 Bay St, Toronto ON");
    const save = page.getByRole("button", { name: "Save changes" }).first();
    await save.click();
    await expect(page.getByRole("alert").filter({ hasText: "couldn't be saved" })).toHaveText(
        "Your settings couldn't be saved. Try again.",
    );
    await expect(page.getByLabel("Postal address")).toHaveValue("200 Bay St, Toronto ON");
    await expect(page.getByText("You have unsaved changes.")).toBeVisible();
    await expect(save).toBeEnabled();

    await save.click();
    await expect(
        page.getByRole("status").filter({ hasText: "Your settings are saved." }),
    ).toBeVisible();
    const saved = await ok(apiAs(request, account).GET("/api/settings"));
    expect(saved.footer.address).toBe("200 Bay St, Toronto ON");
});

test("an API refusal of the summary time is shown under the field", async ({ page, request }) => {
    await signedInAt(page, request, "new", "/settings");
    // A time the browser's own check would stop is slipped into the request after it, so the real
    // API is the one that refuses it.
    await page.route("**/api/settings", async (route) => {
        if (route.request().method() !== "PUT") return route.continue();
        const body: unknown = route.request().postDataJSON();
        await route.continue({
            postData: JSON.stringify({ ...jsonObject(body), brief_at: "25:00" }),
        });
    });
    const response = page.waitForResponse(
        (r) => new URL(r.url()).pathname === "/api/settings" && r.request().method() === "PUT",
    );
    await page.getByLabel("Write my summary of the day at").fill("06:30");
    await page.getByRole("button", { name: "Save changes" }).first().click();
    expect((await response).status()).toBe(422);
    const reason = "Use a 24-hour time such as 08:00.";
    await expect(page.getByRole("alert").filter({ hasText: reason })).toHaveText(reason);
    const field = page.getByLabel("Write my summary of the day at");
    await expect(field).toHaveAttribute("aria-invalid", "true");
    await expect(page.locator("#morning-summary").getByText(reason)).toBeVisible();
    await expect(field).toHaveValue("06:30");

    await page.unroute("**/api/settings");
    await page.reload();
    await expect(page.getByLabel("Write my summary of the day at")).toHaveValue("07:00");
});

for (const scheme of ["light", "dark"] as const) {
    test(`Settings follows a ${scheme} system theme`, async ({ page, request }) => {
        await page.emulateMedia({ colorScheme: scheme });
        await followSystemTheme(page);
        await signedInAt(page, request, "new", "/settings");
        await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
        await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
        const tokens = await page.locator("main").evaluate((el) => {
            const css = getComputedStyle(el);
            return {
                bg: css.getPropertyValue("--bg").trim(),
                card: css.getPropertyValue("--card").trim(),
            };
        });
        expect(tokens).toEqual(
            scheme === "dark"
                ? { bg: "#0f1012", card: "#16171a" }
                : { bg: "#ffffff", card: "#ffffff" },
        );
        const main = await page
            .locator("main")
            .evaluate((el) => getComputedStyle(el).backgroundColor);
        expect(main).toBe(scheme === "dark" ? "rgb(15, 16, 18)" : "rgb(255, 255, 255)");
        const footer = page
            .getByLabel("Postal address")
            .locator("xpath=ancestor::*[contains(@class,'bg-card')][1]");
        expect(await footer.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe(
            scheme === "dark" ? "rgb(22, 23, 26)" : "rgb(255, 255, 255)",
        );
    });
}
