import { expect, test, type Route } from "@playwright/test";

import {
  API_URL,
  apiGet,
  candidateId,
  consentWith,
  eventually,
  messagesOf,
  newAccount,
  onOutreachSearch,
  openAs,
  outboxOf,
  reconnectGmailWith,
  signedInAt,
  threadDraft,
  threadNotice,
  withCode,
} from "./helpers";

/* Gmail on the real stack (plan 9, M4). Connecting starts with GET /api/connections/gmail/start,
   which answers with the consent URL. The e2e API runs with fake providers and no Google client,
   so its consent URL goes straight to the web app's /connect/gmail with a fake code, the way
   Google would after the recruiter allows access. That page posts the code and state to
   POST /api/connections/gmail/callback with the recruiter's sign-in; the API checks the state was
   started by the same recruiter, seals the fake token and answers where to go, which is the page
   the connection started from with ?gmail=connected. Disconnecting removes the connection.
   Nothing here reaches Google. */

type Conn = { provider: string; status: string; handle: string };
type Finish = { outcome: string; reason: string | null; location: string };

const CALLBACK = "/api/connections/gmail/callback";

function isCallback(r: { url(): string; request(): { method(): string } }): boolean {
  return r.url().endsWith(CALLBACK) && r.request().method() === "POST";
}

async function gmailOf(request: Parameters<typeof apiGet>[0], account: { token: string }): Promise<Conn | undefined> {
  return (await apiGet<Conn[]>(request, account, "/api/connections")).find((c) => c.provider === "gmail");
}

test("a new recruiter connects Gmail and comes back to Settings with it connected", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new", "/settings");
  const gmail = page.getByRole("region", { name: "Gmail" });
  await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
  expect(await gmailOf(request, account)).toBeUndefined();

  const start = page.waitForResponse((r) => r.url().includes("/api/connections/gmail/start"));
  await gmail.getByRole("button", { name: "Connect Gmail" }).click();
  const started = await start;
  expect(started.status()).toBe(200);
  expect(new URL(started.url()).searchParams.get("return_to")).toBe("/settings");

  // Back from the consent screen: the outcome is shown once and dropped from the URL.
  await expect(page).toHaveURL(/\/settings$/, { timeout: 15_000 });
  const back = page.getByRole("region", { name: "Gmail" });
  await expect(back.getByRole("status")).toHaveText("Gmail is connected. Approved emails send from it, and Parley reads replies to them.");
  await expect(back.getByTestId("gmail-status")).toHaveText(/^Connected/);
  expect((await gmailOf(request, account))?.status).toBe("ok");

  await page.reload();
  await expect(page.getByRole("region", { name: "Gmail" }).getByTestId("gmail-status")).toHaveText(/^Connected/);
  await expect(page.getByRole("region", { name: "Gmail" }).getByRole("status")).toHaveCount(0);
});

test("a connected Gmail shows its address and disconnects after asking", async ({ page, request }) => {
  const account = await signedInAt(page, request, "active", "/settings");
  const gmail = page.getByRole("region", { name: "Gmail" });
  // The active demo account's Gmail is its own address.
  await expect(gmail.getByTestId("gmail-status")).toHaveText(`Connected as ${account.email}`);

  await gmail.getByRole("button", { name: "Disconnect" }).click();
  await expect(gmail).toContainText("Disconnect Gmail? Nothing sends and replies aren't read until you connect it again.");
  await gmail.getByRole("button", { name: "Keep it" }).click();
  expect((await gmailOf(request, account))?.status).toBe("ok");

  await gmail.getByRole("button", { name: "Disconnect" }).click();
  const removed = page.waitForResponse((r) => r.url().endsWith("/api/connections/gmail") && r.request().method() === "DELETE");
  await gmail.getByRole("button", { name: "Disconnect" }).last().click();
  expect((await removed).status()).toBe(204);
  await expect(gmail.getByRole("status")).toHaveText("Gmail is disconnected. Approved emails wait until you connect it again.");
  await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
  await expect(gmail.getByRole("button", { name: "Connect Gmail" })).toBeVisible();
  expect(await gmailOf(request, account)).toBeUndefined();
});

test("a draft says Gmail isn't connected and holds Approve until it is", async ({ page, request }) => {
  const account = await signedInAt(page, request, "active", "/settings");
  const gmail = page.getByRole("region", { name: "Gmail" });
  await gmail.getByRole("button", { name: "Disconnect" }).click();
  await gmail.getByRole("button", { name: "Disconnect" }).last().click();
  await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");

  // Priya's intro, in her candidate sheet.
  const searches = await apiGet<{ id: string; title: string; status: string }[]>(request, account, "/api/searches");
  const search = searches.find((s) => s.status === "live")!;
  const people = await apiGet<{ rows: { candidate_id: string; name: string }[] }[]>(request, account, `/api/cards?ref=${encodeURIComponent(`people:search:${search.id}:approved`)}`);
  const priya = people[0]!.rows.find((r) => r.name === "Priya Natarajan")!.candidate_id;
  await page.goto(`/searches/${search.id}?candidate=${priya}`);
  const card = page.getByRole("region", { name: /to Priya Natarajan$/ }).and(page.locator('[data-card="draft"]'));
  await expect(card).toContainText("Gmail not connected");
  await expect(card.getByTestId("draft-status")).toContainText("Connect Gmail in Settings to send this.");
  await expect(card.getByRole("button", { name: "Approve and send" })).toBeDisabled();
  await card.getByRole("link", { name: "Open Settings" }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByRole("region", { name: "Gmail" }).getByRole("button", { name: "Connect Gmail" })).toBeVisible();
});

test("the start failing says so and leaves Gmail as it was", async ({ page, request }) => {
  await signedInAt(page, request, "new", "/settings");
  await page.route("**/api/connections/gmail/start**", (route) => route.abort("connectionrefused"));
  const gmail = page.getByRole("region", { name: "Gmail" });
  await gmail.getByRole("button", { name: "Connect Gmail" }).click();
  await expect(gmail.getByRole("alert")).toHaveText("Parley's server can't be reached. Check your connection and try again.");
  await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
  await expect(gmail.getByRole("button", { name: "Connect Gmail" })).toBeEnabled();
});

test("a grant Google stops honouring asks to reconnect in the thread, and reconnecting sends what was waiting", async ({ page, request }) => {
  // Two Gmail reconnects and two waits on the worker (the refused send, then the send after
  // reconnecting) can outlast the default 30s when the whole suite runs in parallel.
  test.slow();
  const { account, search } = await onOutreachSearch(page, request);
  const daniel = await candidateId(request, account, search.id, "Daniel Reyes");
  const intro = (await messagesOf(request, account, daniel)).find((m) => m.status === "draft")!;
  // A grant that connects, then is refused on the first send (the fake's "revoked-on-send"
  // code; a plain "revoked" grant would also fail the mail job's first read).
  await reconnectGmailWith(page, "fake-gmail-revoked-on-send");
  expect((await gmailOf(request, account))?.status).toBe("ok");

  await page.goto(`/searches/${search.id}`);
  await threadDraft(page, "Daniel Reyes").getByRole("button", { name: "Approve and send" }).click();
  await expect(threadDraft(page, "Daniel Reyes").getByTestId("draft-status")).toHaveText(/^Approved\./);

  // The worker's send is refused: the connection fails and a notice asks to reconnect.
  const notice = threadNotice(page, "Gmail stopped accepting Parley's access, so approved emails are waiting.");
  await expect(notice).toBeVisible({ timeout: 20_000 });
  await expect(notice).toHaveAttribute("data-need", "true");
  await expect(notice.getByRole("button", { name: "Reconnect Gmail" })).toBeVisible();
  expect((await gmailOf(request, account))?.status).toBe("failed");
  const waiting = (await messagesOf(request, account, daniel)).find((m) => m.id === intro.id)!;
  expect(waiting.status).toBe("approved");
  expect(new Date(waiting.due_at!).getTime()).toBeGreaterThan(Date.now());
  expect((await outboxOf(request, account)).map((r) => r.message_id)).not.toContain(intro.id);

  await page.reload();
  const card = threadDraft(page, "Daniel Reyes");
  await expect(card.getByTestId("draft-status")).toHaveText("Approved. Gmail needs reconnecting in Settings before this can send.");
  await expect(card.getByTestId("draft-status")).toHaveClass(/text-bad/);

  // Settings shows the failed connection in amber, with Reconnect Gmail.
  await page.goto("/settings");
  const gmail = page.getByRole("region", { name: "Gmail" });
  await expect(gmail).toHaveAttribute("data-need", "true");
  await expect(gmail.getByTestId("gmail-status")).toHaveText("Gmail stopped accepting Parley's access. Reconnect it to keep sending.");
  await expect(gmail.getByTestId("gmail-status")).toHaveClass(/text-bad/);
  await expect(gmail.getByRole("button", { name: "Reconnect Gmail" })).toBeVisible();

  // The notice's fix goes through the consent screen and comes back to the search.
  await page.goto(`/searches/${search.id}`);
  const start = page.waitForResponse((r) => r.url().includes("/api/connections/gmail/start"));
  const back = page.waitForResponse(isCallback);
  await threadNotice(page, "Gmail stopped accepting").getByRole("button", { name: "Reconnect Gmail" }).click();
  expect(new URL((await start).url()).searchParams.get("return_to")).toBe(`/searches/${search.id}`);
  expect(((await (await back).json()) as Finish).location).toBe(`/searches/${search.id}?gmail=connected`);
  await expect(page.getByRole("status").filter({ hasText: "Gmail is connected." })).toBeVisible({ timeout: 15_000 });
  await expect(page).toHaveURL(new RegExp(`/searches/${search.id}$`));
  await expect(threadNotice(page, "Gmail stopped accepting")).toContainText("Resolved");
  await expect(threadNotice(page, "Gmail stopped accepting")).not.toHaveAttribute("data-need", "true");
  expect((await gmailOf(request, account))?.status).toBe("ok");

  // The intro that was waiting goes on the next tick.
  const outbox = await eventually(
    () => outboxOf(request, account),
    (rows) => rows.some((r) => r.message_id === intro.id),
    20_000,
  );
  expect(outbox.find((r) => r.message_id === intro.id)?.to).toBe("daniel.reyes@brightledger.example");
});

for (const { name, change, landing, text } of [
  {
    name: "a code Google refuses",
    change: withCode("fake-gmail-bad"),
    landing: "/settings?gmail=failed",
    text: "Gmail couldn't be connected. Try again in a minute.",
  },
  {
    name: "a grant with a permission left unticked",
    change: withCode("fake-gmail-noscope"),
    landing: "/settings?gmail=denied&reason=scope",
    text: "Gmail wasn't connected because a permission was left unticked. Try again and allow both permissions.",
  },
  {
    name: "a refused consent",
    // What Google sends back when the recruiter clicks Cancel: an error and no code.
    change: (url: URL) => {
      url.searchParams.delete("code");
      url.searchParams.set("error", "access_denied");
    },
    landing: "/settings?gmail=denied&reason=access_denied",
    text: "Gmail wasn't connected because access wasn't granted. Try again and allow both permissions.",
  },
  {
    name: "a tampered link",
    change: (url: URL) => url.searchParams.set("state", "not-a-signed-state"),
    landing: "/settings?gmail=failed&reason=state",
    text: "Gmail couldn't be connected. Try again in a minute.",
  },
]) {
  test(`coming back from ${name} says so and connects nothing`, async ({ page, request }) => {
    const account = await signedInAt(page, request, "new", "/settings");
    await consentWith(page, change);
    const back = page.waitForResponse(isCallback);
    await page.getByRole("region", { name: "Gmail" }).getByRole("button", { name: "Connect Gmail" }).click();
    const callback = await back;
    expect(callback.status()).toBe(200);
    expect(((await callback.json()) as Finish).location).toBe(landing);
    const gmail = page.getByRole("region", { name: "Gmail" });
    await expect(gmail.getByRole("alert")).toHaveText(text, { timeout: 15_000 });
    await expect(page).toHaveURL(/\/settings$/);
    await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
    expect(await gmailOf(request, account)).toBeUndefined();
  });
}

test("coming back on a link that expired says so and connects nothing", async ({ page, request }) => {
  const account = await signedInAt(page, request, "new", "/settings");
  // A state the API signed for this recruiter whose ten minutes are up (a dev issuer route).
  const { state } = await apiGet<{ state: string }>(request, account, "/api/dev/gmail/expired-state");
  await consentWith(page, (url) => url.searchParams.set("state", state));
  const back = page.waitForResponse(isCallback);
  await page.getByRole("region", { name: "Gmail" }).getByRole("button", { name: "Connect Gmail" }).click();
  expect(((await (await back).json()) as Finish).location).toBe("/settings?gmail=failed&reason=expired");
  const gmail = page.getByRole("region", { name: "Gmail" });
  await expect(gmail.getByRole("alert")).toHaveText("Gmail wasn't connected because the link from Google expired. Connect it again.", { timeout: 15_000 });
  await expect(page).toHaveURL(/\/settings$/);
  expect(await gmailOf(request, account)).toBeUndefined();
});

test("a consent link started from someone else's account never connects to it", async ({ page, request }) => {
  // Someone starts a connection on their own account and sends the consent link to a recruiter,
  // who approves it in their own signed-in browser.
  const other = await newAccount(request, "new");
  const started = await request.get(`${API_URL}/api/connections/gmail/start?return_to=/settings`, { headers: { Authorization: `Bearer ${other.token}` } });
  expect(started.ok()).toBe(true);
  const link = new URL(((await started.json()) as { url: string }).url);

  const account = await signedInAt(page, request, "new", "/settings");
  // The page says it's connecting while the API decides (held here until that's been seen).
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(`**${CALLBACK}`, async (route) => {
    await held;
    await route.continue();
  });
  const back = page.waitForResponse(isCallback);
  await page.goto(link.pathname + link.search);
  await expect(page.getByRole("status").filter({ hasText: "Connecting Gmail" })).toBeVisible();
  release();
  expect(((await (await back).json()) as Finish)).toMatchObject({ outcome: "failed", reason: "account" });
  const gmail = page.getByRole("region", { name: "Gmail" });
  await expect(gmail.getByRole("alert")).toHaveText(
    "Gmail wasn't connected because that link was started from a different Parley account. Connect it from your own Settings.",
    { timeout: 15_000 },
  );
  expect(await gmailOf(request, account)).toBeUndefined();
  expect(await gmailOf(request, other)).toBeUndefined();
});

test("coming back to the consent page signed out asks to sign in, then connects", async ({ page, request }) => {
  const account = await newAccount(request, "new");
  const started = await request.get(`${API_URL}/api/connections/gmail/start?return_to=/settings`, { headers: { Authorization: `Bearer ${account.token}` } });
  const link = new URL(((await started.json()) as { url: string }).url);
  await page.goto(link.pathname + link.search);
  await expect(page).toHaveURL(/\/signin\?next=/);
  // Once signed in, the consent page finishes the connection.
  await openAs(page, account, link.pathname + link.search);
  await expect(page.getByRole("region", { name: "Gmail" }).getByRole("status")).toHaveText(/^Gmail is connected\./, { timeout: 15_000 });
  expect((await gmailOf(request, account))?.status).toBe("ok");
});

test("a failed disconnect says so and leaves Gmail connected", async ({ page, request }) => {
  const account = await signedInAt(page, request, "active", "/settings");
  const gmail = page.getByRole("region", { name: "Gmail" });
  await expect(gmail.getByTestId("gmail-status")).toHaveText(`Connected as ${account.email}`);
  await page.route("**/api/connections/gmail", (route) => (route.request().method() === "DELETE" ? route.fulfill({ status: 500, json: {} }) : route.continue()));
  await gmail.getByRole("button", { name: "Disconnect" }).click();
  await gmail.getByRole("button", { name: "Disconnect" }).last().click();
  await expect(gmail.getByRole("alert")).toHaveText("Gmail couldn't be disconnected. Try again.");
  await expect(gmail.getByTestId("gmail-status")).toHaveText(`Connected as ${account.email}`);
  expect((await gmailOf(request, account))?.status).toBe("ok");

  await page.unroute("**/api/connections/gmail");
  await gmail.getByRole("button", { name: "Disconnect" }).last().click();
  await expect(gmail.getByRole("status")).toHaveText("Gmail is disconnected. Approved emails wait until you connect it again.");
  await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
  expect(await gmailOf(request, account)).toBeUndefined();
});

test("the Gmail card shows it's loading until the connections arrive", async ({ page, request }) => {
  const account = await newAccount(request, "active");
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/connections", async (route) => {
    await held;
    await route.continue();
  });
  await openAs(page, account, "/settings");
  const gmail = page.getByRole("region", { name: "Gmail" });
  await expect(gmail).toHaveAttribute("aria-busy", "true");
  // Until then the line says what the session knows: connected, without the address yet.
  await expect(gmail.getByTestId("gmail-status")).toHaveText("Connected");
  release();
  await expect(gmail).not.toHaveAttribute("aria-busy", "true");
  await expect(gmail.getByTestId("gmail-status")).toHaveText(`Connected as ${account.email}`);
});

test("a failed load says so on the Gmail card, and Try again loads it", async ({ page, request }) => {
  const account = await newAccount(request, "active");
  await page.route("**/api/connections", (route) => route.abort("connectionrefused"));
  await openAs(page, account, "/settings");
  const gmail = page.getByRole("region", { name: "Gmail" });
  await expect(gmail.getByRole("alert")).toHaveText("Parley's server can't be reached. Check your connection and try again.");
  await expect(gmail).not.toHaveAttribute("aria-busy", "true");
  await page.unroute("**/api/connections");
  await gmail.getByRole("button", { name: "Try again" }).click();
  await expect(gmail.getByTestId("gmail-status")).toHaveText(`Connected as ${account.email}`);
  await expect(gmail.getByRole("alert")).toHaveCount(0);
});

test("coming back on a consent link that was already used says so and leaves Gmail as it was", async ({ page, request }) => {
  // A recruiter connects, then presses Back onto /connect/gmail: the same state and code again.
  const account = await signedInAt(page, request, "new", "/settings");
  const started = await request.get(`${API_URL}/api/connections/gmail/start?return_to=/settings`, { headers: { Authorization: `Bearer ${account.token}` } });
  expect(started.ok()).toBe(true);
  const link = new URL(((await started.json()) as { url: string }).url);
  expect(link.pathname).toBe("/connect/gmail");
  expect(link.searchParams.get("state")).toBeTruthy();
  expect(link.searchParams.get("code")).toBeTruthy();

  await page.goto(link.pathname + link.search);
  const gmail = page.getByRole("region", { name: "Gmail" });
  await expect(gmail.getByRole("status")).toHaveText(/^Gmail is connected\./, { timeout: 15_000 });
  const before = await apiGet<unknown[]>(request, account, "/api/connections");
  expect((await gmailOf(request, account))?.status).toBe("ok");

  const back = page.waitForResponse(isCallback);
  await page.goto(link.pathname + link.search);
  expect(((await (await back).json()) as Finish)).toMatchObject({ outcome: "failed", reason: "used", location: "/settings?gmail=failed&reason=used" });
  await expect(gmail.getByRole("alert")).toHaveText("Gmail wasn't connected because that link from Google was already used. Connect it again.", { timeout: 15_000 });
  await expect(page).toHaveURL(/\/settings$/);
  // The connection made the first time is untouched.
  await expect(gmail.getByTestId("gmail-status")).toHaveText(`Connected as ${account.email}`);
  expect(await apiGet<unknown[]>(request, account, "/api/connections")).toEqual(before);
});

for (const { name, fail } of [
  { name: "can't reach the server", fail: (route: Route) => route.abort("connectionrefused") },
  { name: "answers with a server error", fail: (route: Route) => route.fulfill({ status: 503, json: { detail: { message: "down" } } }) },
]) {
  test(`a callback that ${name} lands on Settings saying so and connects nothing`, async ({ page, request }) => {
    const account = await signedInAt(page, request, "new", "/settings");
    let called = 0;
    await page.route(`**${CALLBACK}`, async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      called += 1;
      return fail(route);
    });
    await page.getByRole("region", { name: "Gmail" }).getByRole("button", { name: "Connect Gmail" }).click();
    const gmail = page.getByRole("region", { name: "Gmail" });
    await expect(gmail.getByRole("alert")).toHaveText("Gmail couldn't be connected. Try again in a minute.", { timeout: 15_000 });
    await expect(page).toHaveURL(/\/settings$/);
    expect(called).toBeGreaterThan(0);
    await expect(gmail.getByTestId("gmail-status")).toHaveText("Not connected");
    await expect(gmail.getByRole("button", { name: "Connect Gmail" })).toBeEnabled();
    expect(await gmailOf(request, account)).toBeUndefined();
  });
}

test("Gmail's daily sending limit holds the email without asking to reconnect", async ({ page, request }) => {
  const { account, search } = await onOutreachSearch(page, request);
  const daniel = await candidateId(request, account, search.id, "Daniel Reyes");
  const intro = (await messagesOf(request, account, daniel)).find((m) => m.status === "draft")!;
  // A grant that connects, then meets Gmail's daily limit on every send (the fake's "dailylimit" code).
  await reconnectGmailWith(page, "fake-gmail-dailylimit");

  await page.goto(`/searches/${search.id}`);
  await threadDraft(page, "Daniel Reyes").getByRole("button", { name: "Approve and send" }).click();
  await expect(threadDraft(page, "Daniel Reyes").getByTestId("draft-status")).toHaveText(/^Approved\./);

  // The worker tries, Gmail says the quota is used up, and the email waits about an hour.
  const held = await eventually(
    () => messagesOf(request, account, daniel),
    (rows) => {
      const m = rows.find((r) => r.id === intro.id);
      return !!m && m.status === "approved" && new Date(m.due_at!).getTime() > Date.now() + 30 * 60_000;
    },
    20_000,
  );
  expect(held.find((r) => r.id === intro.id)?.status).toBe("approved");
  await page.reload();
  const card = threadDraft(page, "Daniel Reyes");
  await expect(card.getByTestId("draft-status")).toHaveText(/^Approved\. Gmail's sending limit for your account is reached, so Parley will try again later\. Sends /);
  // Reconnecting can't lift a quota, so the connection stays ok and nothing asks for it.
  expect((await gmailOf(request, account))?.status).toBe("ok");
  await expect(threadNotice(page, "Gmail stopped accepting Parley's access")).toHaveCount(0);
  expect((await outboxOf(request, account)).map((r) => r.message_id)).not.toContain(intro.id);
});
