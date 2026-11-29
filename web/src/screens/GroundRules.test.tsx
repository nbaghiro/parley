import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { App } from "@/App";
import { resetSearches } from "@/lib/searches";
import { resetThemeStore } from "@/ui/theme";
import { AVERY, fakeApi, type FakeCall, type FakeHandler, type FakeReply } from "@/test/fakeApi";
import { fakeDevAuth } from "@/test/fakeAuth";

let restore: (() => void) | undefined;
let undo: (() => void) | undefined;
let calls: FakeCall[] = [];

function start(
  settings: unknown = AVERY.rules,
  put: { status?: number; body?: unknown } = {},
  extra: Record<string, FakeHandler | FakeReply> = {},
  resetUrl = true,
) {
  const api = fakeApi({
    "GET /api/me": { body: AVERY },
    "GET /api/searches": { body: [] },
    "GET /api/settings": { body: settings },
    "PUT /api/settings": (body) => ({ status: put.status ?? 200, body: put.body ?? body }),
    "GET /api/connections": { body: [] },
    "GET /api/blocks": { body: [] },
    "GET /api/log": { body: { entries: [], before: null } },
    "GET /api/settings/usage": { body: { sends_today: 3, daily_limit: 40, quiet_until: null, tz: "America/Toronto" } },
    ...extra,
  });
  restore = api.restore;
  undo = fakeDevAuth({ signedIn: true }).restore;
  calls = api.calls;
  if (resetUrl) window.history.replaceState(null, "", "/rules");
  render(<App />);
}

beforeEach(() => {
  resetSearches();
  resetThemeStore();
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  restore?.();
  undo?.();
  window.history.replaceState(null, "", "/");
});

function saveButtons() {
  return screen.getAllByRole("button", { name: "Save changes" });
}

describe("Ground rules", () => {
  it("starts clean, saves a changed rule and confirms it", async () => {
    start({ ...AVERY.rules, daily_limit: 40 });
    await screen.findByRole("heading", { name: "Ground rules" });
    expect(saveButtons()[0]!.hasAttribute("disabled")).toBe(true);

    fireEvent.click(screen.getByRole("radio", { name: /Intros only/ }));
    fireEvent.change(screen.getByLabelText("Send at most"), { target: { value: "25" } });
    expect(screen.getByText("You have unsaved changes.")).toBeTruthy();
    fireEvent.click(saveButtons()[0]!);

    expect(await screen.findByText("Your rules are saved. They apply from the next action.")).toBeTruthy();
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.body).toMatchObject({
      approval: "intro_only",
      daily_limit: 25,
      // Fields Settings owns go back as they were.
      footer: AVERY.rules.footer,
      brief_at: AVERY.rules.brief_at,
    });
  });

  it("blocks saving a broken rule and says why", async () => {
    start();
    await screen.findByRole("heading", { name: "Ground rules" });
    fireEvent.change(screen.getByLabelText("Send at most"), { target: { value: "0" } });
    fireEvent.click(saveButtons()[0]!);
    expect(await screen.findByText("Use a whole number from 1 to 200.")).toBeTruthy();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });

  it("adds and removes hand-off rules", async () => {
    start();
    await screen.findByRole("heading", { name: "Ground rules" });
    fireEvent.change(screen.getByLabelText("New hand-off rule"), { target: { value: "asks about visas" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect((screen.getByLabelText("Hand-off rule 4") as HTMLInputElement).value).toBe("asks about visas");
    fireEvent.click(screen.getAllByRole("button", { name: "Remove" })[0]!);
    fireEvent.click(saveButtons()[0]!);
    await screen.findByText(/Your rules are saved/);
    expect((calls.find((c) => c.method === "PUT")?.body as { handoff: string[] }).handoff).toEqual([
      "asks to speak to a person",
      "wants to reschedule",
      "asks about visas",
    ]);
  });

  it("keeps an edit made before the settings refresh arrives, even one that cleans to the same rules", async () => {
    let answer: (reply: { body: unknown }) => void = () => {};
    const api = fakeApi({
      "GET /api/me": { body: AVERY },
      "GET /api/searches": { body: [] },
      "GET /api/settings": () => new Promise((resolve) => (answer = resolve)),
      "GET /api/connections": { body: [] },
      "GET /api/blocks": { body: [] },
      "GET /api/log": { body: { entries: [], before: null } },
    });
    restore = api.restore;
    undo = fakeDevAuth({ signedIn: true }).restore;
    window.history.replaceState(null, "", "/rules");
    render(<App />);
    await screen.findByRole("heading", { name: "Ground rules" });
    const first = AVERY.rules.handoff[0]!;
    fireEvent.change(screen.getByLabelText("New hand-off rule"), { target: { value: ` ${first.toUpperCase()} ` } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    const added = `Hand-off rule ${AVERY.rules.handoff.length + 1}`;
    expect(screen.getByLabelText(added)).toBeTruthy();
    answer({ body: AVERY.rules });
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect((screen.getByLabelText(added) as HTMLInputElement).value).toBe(first.toUpperCase());
  });

  it("shows the API's error when saving fails", async () => {
    start(AVERY.rules, { status: 500, body: { detail: "boom" } });
    await screen.findByRole("heading", { name: "Ground rules" });
    fireEvent.change(screen.getByLabelText("Send at most"), { target: { value: "30" } });
    fireEvent.click(saveButtons()[0]!);
    expect(await screen.findByText("Your rules couldn't be saved. Try again.")).toBeTruthy();
  });

  it("lists who Parley never contacts, adds an address and removes only the ones added by hand", async () => {
    let rows = [
      { id: "b1", value: "ethan.brooks@example.com", reason: "opt_out", created_at: "2026-11-02T10:00:00Z" },
      { id: "b2", value: "old.friend@example.com", reason: "manual", created_at: "2026-11-01T10:00:00Z" },
    ];
    start(AVERY.rules, {}, {
      "GET /api/blocks": () => ({ body: rows }),
      "POST /api/blocks": (body) => {
        const row = { id: "b3", value: (body as { value: string }).value, reason: "manual", created_at: "2026-11-28T10:00:00Z" };
        rows = [row, ...rows];
        return { status: 201, body: row };
      },
      "DELETE /api/blocks/b2": () => ({ status: 204 }),
    });
    const list = await screen.findByRole("region", { name: "Never contact" });
    await within(list).findByText("ethan.brooks@example.com");
    expect(within(list).getByText(/^Unsubscribed/)).toBeTruthy();
    expect(within(list).queryByRole("button", { name: "Remove ethan.brooks@example.com" })).toBeNull();
    expect(within(list).getByText("Stays on the list")).toBeTruthy();

    const box = within(list).getByLabelText("Email address or LinkedIn profile URL");
    fireEvent.change(box, { target: { value: "not an address" } });
    fireEvent.click(within(list).getByRole("button", { name: "Add to the list" }));
    expect(within(list).getByRole("alert").textContent).toMatch(/^That isn't an email address/);

    fireEvent.change(box, { target: { value: "  Pat@Rival.example " } });
    fireEvent.click(within(list).getByRole("button", { name: "Add to the list" }));
    await within(list).findByText("pat@rival.example is on the list. Parley won't contact it.");
    expect(calls.find((c) => c.method === "POST" && c.path === "/api/blocks")?.body).toEqual({ value: "pat@rival.example" });

    fireEvent.click(within(list).getByRole("button", { name: "Remove old.friend@example.com" }));
    await within(list).findByText("old.friend@example.com is off the list.");
    expect(within(list).queryByRole("button", { name: "Remove old.friend@example.com" })).toBeNull();
  });

  it("says when no one is on the list, and when it can't be loaded", async () => {
    start();
    const list = await screen.findByRole("region", { name: "Never contact" });
    await within(list).findByText(/^No one yet\./);
    cleanup();
    restore?.();
    undo?.();

    start(AVERY.rules, {}, { "GET /api/blocks": { status: 500, body: { detail: "boom" } } });
    const failed = await screen.findByRole("region", { name: "Never contact" });
    expect((await within(failed).findByRole("alert")).textContent).toBe("The list couldn't be loaded.");
  });

  it("shows the Gmail it sends from, coming back here after Google", async () => {
    start(AVERY.rules, {}, {
      "GET /api/connections": { body: [{ provider: "gmail", handle: "avery@northwind.example", status: "ok", created_at: "2026-11-20T10:00:00Z" }] },
    });
    const gmail = await screen.findByRole("region", { name: "Gmail" });
    await within(gmail).findByText(/avery@northwind\.example/);
  });

  it("lists recent decisions in the API's words with who made them and why, and loads older ones", async () => {
    const row = (id: string, who: string, text: string, why: string | null = null) => ({
      id,
      run_id: null,
      actor: who === "You" ? "user" : "worker",
      verb: "stage.changed",
      subject: "candidate:c1",
      data: {},
      created_at: "2026-11-27T15:00:00Z",
      who,
      text,
      why,
    });
    const page1 = {
      entries: [
        row("l1", "You", "Approved Maya Okafor", "Approved from the people card"),
        row("l3", "You", "Changed the daily limit and approval"),
        row("l4", "You", "Paused Senior Backend Engineer"),
      ],
      before: "l4",
    };
    const page2 = { entries: [row("l5", "Parley", "Held back the message to Daniel Reyes", "Daniel Reyes is on your never-contact list.")], before: null };
    const asked: URL[] = [];
    start(AVERY.rules, {}, {
      "GET /api/log": (_body, url) => {
        asked.push(url);
        return { body: url.searchParams.get("before") === "l4" ? page2 : page1 };
      },
    });
    const card = await screen.findByRole("region", { name: "Recent decisions" });
    const list = await within(card).findByRole("list", { name: "Decisions" });
    const items = within(list).getAllByRole("listitem");
    expect(items.map((i) => i.textContent)).toEqual([
      expect.stringContaining("You: Approved Maya OkaforApproved from the people card"),
      expect.stringContaining("You: Changed the daily limit and approval"),
      expect.stringContaining("You: Paused Senior Backend Engineer"),
    ]);
    expect(asked[0]?.searchParams.get("decisions")).toBe("true");

    fireEvent.click(within(card).getByRole("button", { name: "Show older" }));
    await within(card).findByText("Held back the message to Daniel Reyes", { exact: false });
    expect(within(card).getByText("Daniel Reyes is on your never-contact list.")).toBeTruthy();
    expect(within(card).queryByRole("button", { name: "Show older" })).toBeNull();
  });

  it("shows today's sends against the limit and whether it's quiet hours", async () => {
    start(AVERY.rules, {}, {
      "GET /api/settings/usage": { body: { sends_today: 40, daily_limit: 40, quiet_until: "2026-11-29T13:00:00Z", tz: "America/Toronto" } },
    });
    expect((await screen.findByTestId("sends-today")).textContent).toBe("40 of 40 sent today");
    expect((await screen.findByTestId("quiet-now")).textContent).toBe(
      "It's quiet hours now, so approved emails wait until 8:00 AM. Today's limit is reached, so more emails go out tomorrow.",
    );
  });

  it("says when today's sends can't be loaded, and Try again reads them", async () => {
    let fail = true;
    start(AVERY.rules, {}, {
      "GET /api/settings/usage": () =>
        fail ? { status: 500, body: { detail: "boom" } } : { body: { sends_today: 2, daily_limit: 40, quiet_until: null, tz: "America/Toronto" } },
    });
    expect((await screen.findByText("Today's sends couldn't be loaded.")).getAttribute("role")).toBe("alert");
    fail = false;
    fireEvent.click(screen.getAllByRole("button", { name: "Try again" })[0]!);
    expect((await screen.findByTestId("sends-today")).textContent).toBe("2 of 40 sent today");
    expect(screen.getByTestId("quiet-now").textContent).toBe("It isn't quiet hours now.");
  });

  it("says when there are no decisions yet, and when they can't be loaded", async () => {
    start();
    const card = await screen.findByRole("region", { name: "Recent decisions" });
    await within(card).findByText(/^No decisions yet\./);
    cleanup();
    restore?.();
    undo?.();

    let fail = true;
    start(AVERY.rules, {}, {
      "GET /api/log": () => (fail ? { status: 500, body: { detail: "boom" } } : { body: { entries: [], before: null } }),
    });
    const failed = await screen.findByRole("region", { name: "Recent decisions" });
    expect((await within(failed).findByRole("alert")).textContent).toBe("The recent decisions couldn't be loaded.");
    fail = false;
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    await within(failed).findByText(/^No decisions yet\./);
  });
});
