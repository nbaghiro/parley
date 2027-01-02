import { fileURLToPath } from "node:url";

import {
    expect,
    test,
    INTRO_AND_FOLLOW_UP,
    MARKETING_HEADING,
    apiAs,
    contactedCandidate,
    holds,
    ok,
    openAs,
    send,
    sentTo,
    sidebar,
    stringIn,
    thread,
    todayHeading,
} from "./helpers";
import { must } from "../src/test/helpers";

/* Deleting an account that has work under way: a sequence with a follow-up still to come and a
   file attached in the search's thread. After Delete account in Settings nothing more reaches
   Gmail, the file's link stops working, the unsubscribe link in the email that already went
   still answers, and signing up again with the same address starts an empty account. (The dev
   issuer refuses a deleted account's address for an hour, as its `sub` comes from the address;
   a real sign-up gets a new one, so the spec signs up again on the production sign-up screens
   the neon project serves, which run against the API's stand-in for Neon Auth.) */

const PDF_FIXTURE = fileURLToPath(new URL("./fixtures/job-description.pdf", import.meta.url));
const SIGN_UP = "http://localhost:8035/signup";
// The stand-in's code for every address.
const CODE = "000000";
// A sequence day lasts six seconds under the e2e TIME_SCALE; the follow-up is on day 3.
const FOLLOW_UP_DUE_MS = 3 * 6_000;

test("deleting an account mid-sequence stops its follow-up, its file and its rows; signing up again starts empty", async ({
    page,
    request,
}) => {
    test.slow();
    const { account, search, candidateId } = await contactedCandidate(request, {
        sequence: INTRO_AND_FOLLOW_UP,
    });
    const [sentIntro] = await sentTo(request, account, candidateId);
    const intro = must(sentIntro);
    const introAt = Date.parse(intro.sent_at);

    // The recruiter attaches the description in the search's thread, then opens it there.
    await openAs(page, account, `/searches/${search.id}`);
    const chooser = page.waitForEvent("filechooser");
    await page.getByRole("button", { name: "Attach a file" }).click();
    await (await chooser).setFiles(PDF_FIXTURE);
    await expect(
        page.getByRole("list", { name: "Attached files" }).getByText("job-description.pdf"),
    ).toBeVisible();
    await send(page, "The full description for this role.");
    const file = thread(page)
        .getByRole("article", { name: /, you$/ })
        .last()
        .getByRole("region", { name: "File: job-description.pdf" });
    const opened = page.waitForResponse(
        (r) => r.url().endsWith("/api/act") && r.request().method() === "POST",
    );
    await file.getByRole("button", { name: "Open" }).click();
    const answer = await opened;
    expect(answer.status()).toBe(200);
    const fileUrl = stringIn(await answer.json(), "url");
    await expect(file.getByRole("button", { name: "Show less" })).toBeVisible();
    expect((await request.get(fileUrl)).status()).toBe(200);

    await page.goto("/settings");
    await page.getByRole("button", { name: "Delete account" }).click();
    await page.getByLabel(`Type ${account.email} to confirm`).fill(account.email);
    await page.getByRole("button", { name: "Delete my account" }).click();
    await expect(page.getByRole("heading", { name: MARKETING_HEADING })).toBeVisible();
    expect((await apiAs(request, account).GET("/api/me")).response.status).toBe(401);

    // The file's signed link, still within its lifetime, finds nothing.
    expect((await request.get(fileUrl)).status()).toBe(404);
    // The unsubscribe link in the intro that already went still answers the person.
    const unsubscribe = await request.get(must(intro.unsubscribe_url));
    expect(unsubscribe.status()).toBeLessThan(500);

    // Signing up again with the same address, through sign-up and the emailed code: a new,
    // empty account on the same mailbox.
    await page.goto(SIGN_UP);
    await page.getByLabel("Name").fill(account.name);
    await page.getByLabel("Work email").fill(account.email);
    await page.getByLabel("Password").fill("correct horse battery");
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await page.getByLabel("Code").fill(CODE);
    await page.getByRole("button", { name: "Create account" }).click();
    await expect(todayHeading(page, account.name)).toBeVisible();
    await expect(sidebar(page)).toContainText(account.email);
    await expect(page.getByText("Nothing needs you right now")).toBeVisible();
    await expect(sidebar(page).getByRole("navigation", { name: "Searches" })).not.toContainText(
        search.title,
    );
    await sidebar(page).getByRole("link", { name: "People" }).click();
    await expect(
        page.getByText("No one yet. People Parley finds or you add show up here."),
    ).toBeVisible();
    // The browser's session cookie, for reading the mailbox as the new account.
    const again = apiAs(page.request);
    // Nothing else leaves that mailbox past the follow-up's day: only the intro, now nobody's.
    await holds(
        async () => ok(again.GET("/api/dev/gmail/sent")),
        (rows) =>
            rows.length === 1 &&
            rows[0]?.gmail_id === intro.gmail_id &&
            rows[0].candidate_id === null,
        introAt + FOLLOW_UP_DUE_MS + 12_000,
        "nothing sent after the deletion",
    );
});
