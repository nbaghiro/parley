import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/App";
import { cardStore } from "@/lib/cards";
import { resetSearches } from "@/lib/searches";
import { fakeDevAuth } from "@/test/fakeAuth";
import { AVERY, fakeApi, type FakeHandler, type FakeReply } from "@/test/fakeApi";

let restore: Array<() => void> = [];

beforeEach(() => {
  resetSearches();
  cardStore.reset();
  localStorage.clear();
  restore.push(fakeDevAuth({ signedIn: true }).restore);
});

afterEach(() => {
  cleanup();
  restore.forEach((r) => r());
  restore = [];
  window.history.replaceState(null, "", "/");
});

const at = (h: number, m = 0, daysAgo = 0) => {
  const d = new Date();
  d.setDate(d.getDate() - daysAgo);
  d.setHours(h, m, 0, 0);
  return d.toISOString();
};

const BRIEF = {
  id: "b1",
  search_id: null,
  speaker: "parley",
  kind: "update",
  attachments: [],
  body: "Overnight I scored **4 new people** and got 2 replies. Start with the Payments search.",
  cards: [
    { type: "needs", ref: "user:u1" },
    { type: "stats", ref: "user:u1" },
  ],
  created_at: at(0, 1),
};

const NEEDS = {
  type: "needs",
  ref: "user:u1",
  key: "needs:user:u1",
  search_id: null,
  search_title: null,
  total: 5,
  groups: [
    { key: "handoffs", label: "Handed to you", count: 0, line: "", first: null },
    { key: "replies", label: "Replies", count: 1, line: "Fatima Haddad: asked about on-call", first: "reply:message:m1" },
    { key: "drafts", label: "Messages to approve", count: 0, line: "", first: null },
    { key: "people", label: "People to review", count: 3, line: "Senior Backend Engineer", first: "person:candidate:c1" },
    { key: "proposals", label: "Suggestions", count: 0, line: "", first: null },
    { key: "connections", label: "Connections", count: 1, line: "Gmail needs reconnecting", first: "connection:connection:gmail" },
  ],
};

const FUNNEL = { sourced: 40, qualified: 12, contacted: 10, replied: 3, interested: 1, handed_off: 0 };

const STATS = {
  type: "stats",
  ref: "user:u1",
  key: "stats:user:u1",
  scope: "user",
  search_id: null,
  title: "All searches",
  status: null,
  since: null,
  funnel: FUNNEL,
  reply_rate: 30,
  days: [],
  trend: [0, 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0],
  sent_trend: [],
  today: { sent: 0, replies: 0, added: 0 },
  searches: [{ search_id: "s1", title: "Senior Backend Engineer", status: "running", funnel: FUNNEL, reply_rate: 30, trend: [] }],
};

function sse(events: [string, object][]): string {
  return events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");
}

/** GET /api/today for the turns: the summary is the brief when it's there, and the recruiter
    has started when one of the turns is theirs. */
function todayOf(messages: object[], extra: Record<string, unknown> = {}) {
  const brief = messages.find((m) => (m as { id: string }).id === "b1") as typeof BRIEF | undefined;
  return {
    name: "Avery Chen",
    first_name: "Avery",
    date: "2026-11-28",
    summary: brief ? { turn_id: brief.id, body: brief.body, cards: brief.cards, created_at: brief.created_at } : null,
    needs_total: 5,
    needs_key: "needs:user:u1",
    stats_key: "stats:user:u1",
    has_searches: true,
    started: messages.some((m) => (m as { speaker: string }).speaker === "you"),
    brief_at: "07:00",
    tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
    brief_due_at: new Date(Date.now() + 3600_000).toISOString(),
    ...extra,
  };
}

function setup(routes: Record<string, FakeHandler | FakeReply> = {}, messages: object[] = [BRIEF]) {
  const api = fakeApi({
    "GET /api/me": { body: AVERY },
    "GET /api/today": { body: todayOf(messages) },
    "GET /api/searches": { body: [{ id: "s1", title: "Senior Backend Engineer", status: "running", needs: 4, status_line: "Running · 4 in outreach" }] },
    "GET /api/turns": { body: { turns: messages, before: null } },
    "GET /api/cards": (_b, url) => ({
      body: url.searchParams.getAll("ref").map((k) => (k.startsWith("needs:") ? NEEDS : k.startsWith("stats:") ? STATS : { type: "unavailable", key: k, ref: k, reason: "not_found", message: "Gone." })),
    }),
    ...routes,
  });
  restore.push(api.restore);
  window.history.replaceState(null, "", "/");
  render(<App />);
  return api;
}

describe("Today", () => {
  it("opens on the question with the morning summary and what needs you", async () => {
    const api = setup();
    expect(await screen.findByRole("heading", { name: "What should we work on, Avery?" })).toBeTruthy();
    const summary = await screen.findByTestId("today-summary");
    await within(summary).findByText("4 new people");
    expect(summary.textContent).toContain("Start with the Payments search.");
    expect(api.calls.find((c) => c.path === "/api/today")?.method).toBe("GET");
    expect(screen.getByTestId("today-date").textContent).toBe("Saturday, November 28");

    const needs = await screen.findByRole("region", { name: "Needs you" });
    expect(needs.getAttribute("data-need")).toBe("true");
    expect(within(needs).getByText("5 items")).toBeTruthy();
    expect(within(needs).getByText("people to review")).toBeTruthy();
    expect(within(needs).getByText("reply to answer")).toBeTruthy();
    expect(within(needs).getByText("connection to fix")).toBeTruthy();
    // The summary's other cards come under it.
    expect(await screen.findByRole("region", { name: "Pipeline" })).toBeTruthy();
    expect(screen.getByText("Morning brief")).toBeTruthy();
  });

  it("Start review and a line's Open go to Needs you", async () => {
    setup({ "GET /api/needs": { body: { total: 0, groups: [] } } });
    const needs = await screen.findByRole("region", { name: "Needs you" });
    fireEvent.click(await within(needs).findByRole("button", { name: "Open people to review" }));
    expect(window.location.pathname + window.location.search).toBe("/needs?tab=people");
  });

  it("says when the summary arrives, on the recruiter's clock, and still shows what's waiting", async () => {
    setup({ "GET /api/today": { body: todayOf([], { brief_at: "23:30", tz: "Pacific/Kiritimati" }) } }, []);
    const summary = await screen.findByTestId("today-summary");
    await waitFor(() =>
      expect(summary.textContent).toBe("Your summary of the day arrives at 11:30 PM Kiritimati time. Until then, here's what's waiting."),
    );
    expect(await screen.findByRole("region", { name: "Needs you" })).toBeTruthy();
  });

  it("says there's no summary yet once its time has passed", async () => {
    setup({ "GET /api/today": { body: todayOf([], { brief_due_at: new Date(Date.now() - 60_000).toISOString() }) } }, []);
    const summary = await screen.findByTestId("today-summary");
    await waitFor(() => expect(summary.textContent).toBe("There's no summary yet today. Here's what's waiting."));
  });

  it("shows only the summary the API names, never another Parley message from today", async () => {
    const chat = { ...BRIEF, id: "p2", body: "Here is an ordinary answer.", cards: [] };
    setup({ "GET /api/today": { body: todayOf([]) } }, [chat]);
    const summary = await screen.findByTestId("today-summary");
    await waitFor(() => expect(summary.textContent).toContain("Your summary of the day arrives at 7:00 AM."));
    expect(summary.textContent).not.toContain("ordinary answer");
  });

  it("says when Today can't be loaded, and Try again reads it", async () => {
    let fail = true;
    setup({ "GET /api/today": () => (fail ? { status: 500, body: { detail: "boom" } } : { body: todayOf([BRIEF]) }) });
    const summary = await screen.findByTestId("today-summary");
    expect((await within(summary).findByRole("alert")).textContent).toBe("Today's summary couldn't be loaded.");
    fail = false;
    fireEvent.click(within(summary).getByRole("button", { name: "Try again" }));
    await within(summary).findByText("4 new people");
  });

  it("turns into the Today conversation when the recruiter sends, with no search", async () => {
    const reply = { ...BRIEF, id: "m3", kind: "message", body: "Three people wait on the Payments search.", cards: [], created_at: new Date(Date.now() + 1000).toISOString() };
    const mine = { ...BRIEF, id: "m2", speaker: "you", kind: "message", body: "What needs me today?", cards: [], created_at: new Date().toISOString() };
    let stored: object[] = [BRIEF];
    const api = setup({
      "GET /api/turns": () => ({ body: { turns: stored, before: null } }),
      "POST /api/chat": () => {
        stored = [BRIEF, mine, reply];
        return { raw: sse([["message", { id: "m3", speaker: "parley" }], ["text", { delta: "Three people wait on the Payments search." }], ["done", { id: "m3" }]]) };
      },
    });
    const box = await screen.findByLabelText("Message Parley");
    fireEvent.change(box, { target: { value: "What needs me today?" } });
    fireEvent.keyDown(box, { key: "Enter" });

    const log = await screen.findByRole("log", { name: "Conversation" });
    await within(log).findByText("Three people wait on the Payments search.");
    expect(within(log).getByText("What needs me today?")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "What should we work on, Avery?" })).toBeNull();
    expect(screen.getByText("Conversation")).toBeTruthy();
    const post = api.calls.find((c) => c.method === "POST" && c.path === "/api/chat");
    expect(post?.body).toEqual({ body: "What needs me today?" });
  });

  it("opens on the conversation when the recruiter already wrote today", async () => {
    const mine = { ...BRIEF, id: "m2", speaker: "you", kind: "message", body: "Pause the designer search.", cards: [], created_at: new Date().toISOString() };
    const errors = vi.spyOn(console, "error");
    setup({}, [BRIEF, mine]);
    const log = await screen.findByRole("log", { name: "Conversation" });
    expect(within(log).getByText("Pause the designer search.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "What needs me today?" })).toBeTruthy();
    // The brief is Parley's own update, set apart from replies.
    expect(within(log).getByRole("article", { name: "Parley, update" })).toBeTruthy();
    // The summary's needs and stats cards share a ref (the recruiter), and both show in the thread.
    expect(await within(log).findByRole("region", { name: "Needs you" })).toBeTruthy();
    expect(await within(log).findByRole("region", { name: "Pipeline" })).toBeTruthy();
    expect(errors.mock.calls.filter((c) => String(c[0]).includes("same key"))).toEqual([]);
    errors.mockRestore();
  });

  it("keeps a refused message in the box and says why", async () => {
    setup({ "POST /api/chat": { status: 422, body: { detail: { code: "empty_message", message: "Write a message or attach a file." } } } });
    const box = await screen.findByLabelText("Message Parley");
    fireEvent.change(box, { target: { value: "Hello" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect((await screen.findByRole("alert")).textContent).toBe("Write a message or attach a file.");
    expect((screen.getByLabelText("Message Parley") as HTMLTextAreaElement).value).toBe("Hello");
    expect(screen.getByRole("heading", { name: "What should we work on, Avery?" })).toBeTruthy();
  });

  it("puts the cursor in the composer on /", async () => {
    setup();
    const box = await screen.findByLabelText("Message Parley");
    fireEvent.keyDown(window, { key: "/" });
    expect(document.activeElement).toBe(box);
  });

  it("links the summary's time to Settings and shows the week's pipeline", async () => {
    setup();
    const daily = await screen.findByRole("link", { name: "Daily at 7:00 AM" });
    expect(daily.getAttribute("href")).toBe("/settings");
    fireEvent.click(screen.getByRole("button", { name: "This week" }));
    const pop = await screen.findByRole("dialog", { name: "This week" });
    expect(await within(pop).findByRole("region", { name: "Pipeline" })).toBeTruthy();
  });
});
