import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import {
    INTRO_AND_FOLLOW_UP,
    MARKETING_HEADING,
    apiAs,
    contactedCandidate,
    holds,
    ok,
    openAs,
    sentTo,
    stringIn,
} from "./helpers";
import { must } from "../src/test/must";

/* Deleting an account that has work under way: a sequence with a follow-up still to come and a
   file uploaded to the search. After Delete account in Settings nothing more reaches Gmail, the
   file's link stops working, the unsubscribe link in the email that already went still answers,
   and signing up again with the same address starts an empty account. (The dev issuer refuses a
   deleted account's address for an hour, as its `sub` comes from the address; a real sign-up
   gets a new one, so the spec signs up again through the sign-in stand-in.) */

const PDF_FIXTURE = fileURLToPath(new URL("./fixtures/job-description.pdf", import.meta.url));
const API_URL = process.env.E2E_API_URL ?? "http://localhost:8033";
// The sign-in routes check the Origin a browser sends: the web app's own.
const APP_ORIGIN = "http://localhost:8034";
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

    const uploaded = await request.post(`${API_URL}/api/files`, {
        headers: { Authorization: `Bearer ${account.token}` },
        multipart: {
            file: {
                name: "job-description.pdf",
                mimeType: "application/pdf",
                buffer: await readFile(PDF_FIXTURE),
            },
            search_id: search.id,
        },
    });
    expect(uploaded.status()).toBe(201);
    const key = stringIn(await uploaded.json(), "key");
    const { url: fileUrl } = await ok(
        apiAs(request, account).GET("/api/files/url", { params: { query: { key } } }),
    );
    expect((await request.get(fileUrl)).status()).toBe(200);

    await openAs(page, account, "/settings");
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

    // Signing up again with the same address, through sign-up and the emailed code (the API's
    // stand-in for Neon Auth): a new, empty account on the same mailbox.
    const headers = { Origin: APP_ORIGIN };
    const up = await request.post(`${API_URL}/api/auth/sign-up`, {
        data: { name: account.name, email: account.email, password: "correct horse battery" },
        headers,
    });
    expect(up.status(), await up.text()).toBe(200);
    const verified = await request.post(`${API_URL}/api/auth/verify`, {
        data: { email: account.email, code: "000000" },
        headers,
    });
    expect(verified.status(), await verified.text()).toBe(200);
    const again = apiAs(request);
    expect((await ok(again.GET("/api/me"))).user.email).toBe(account.email);
    expect(await ok(again.GET("/api/searches"))).toEqual([]);
    expect(
        (await ok(again.GET("/api/people", { params: { query: { limit: 100 } } }))).people,
    ).toEqual([]);
    expect(
        (await ok(again.GET("/api/decisions", { params: { query: { status: "open" } } })))
            .decisions,
    ).toEqual([]);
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
