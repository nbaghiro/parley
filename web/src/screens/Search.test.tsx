import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { App } from "@/App";
import { PLAN_BRIEF } from "@/cards/fixtures";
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

const SEARCH = { id: "s1", title: "Senior Backend Engineer, Payments", status: "draft", brief: PLAN_BRIEF, next_source_at: null, created_at: "2026-11-27T10:00:00Z" };
const today = (h: number, m = 0) => {
  const d = new Date();
  d.setHours(h, m, 0, 0);
  return d.toISOString();
};
const USER_MSG = { id: "m1", search_id: "s1", candidate_id: null, channel: "chat", speaker: "user", subject: null, body: "Here's the payments role.", cards: [{ type: "file", ref: "file:k1" }], status: null, created_at: today(9, 0) };
const PLAN_MSG = { ...USER_MSG, id: "m2", speaker: "planner", body: "Here's the plan. **Change anything** before I start.", cards: [{ type: "plan", ref: "search:s1" }], created_at: today(9, 1) };
const PLAN_CARD = { type: "plan", ref: "search:s1", key: "plan:search:s1", search_id: "s1", title: SEARCH.title, status: "draft", brief: PLAN_BRIEF, missing: [], can_start: true };
const FILE_CARD = { type: "file", ref: "file:k1", key: "file:file:k1", file_key: "k1", name: "jd.pdf", pages: 2, lines: ["Senior Backend Engineer"], text: null };

function sse(events: [string, object][]): string {
  return events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");
}

function setup(routes: Record<string, FakeHandler | FakeReply> = {}, messages: object[] = [USER_MSG, PLAN_MSG]) {
  const api = fakeApi({
    "GET /api/me": { body: AVERY },
    "GET /api/searches": { body: [{ id: "s1", title: SEARCH.title, status: "draft", needs: 1 }] },
    "GET /api/searches/s1": { body: SEARCH },
    "GET /api/messages": { body: { messages, before: null } },
    "GET /api/cards": (_b, url) => ({
      body: url.searchParams.getAll("ref").map((k) => (k.startsWith("plan:") ? PLAN_CARD : k.startsWith("file:") ? FILE_CARD : { type: "unavailable", key: k, ref: k, reason: "not_found", card_type: "x", message: "Gone." })),
    }),
    ...routes,
  });
  restore.push(api.restore);
  return api;
}

function open(path = "/searches/s1") {
  window.history.replaceState(null, "", path);
  render(<App />);
}

describe("the search conversation", () => {
  it("shows the thread with its day, both speakers and their cards", async () => {
    setup();
    open();
    const log = await screen.findByRole("log", { name: "Conversation" });
    expect(within(log).getByRole("separator", { name: "Today" })).toBeTruthy();
    expect(await within(log).findByText("Here's the payments role.")).toBeTruthy();
    const parley = within(log).getByRole("article", { name: "Parley, Planner" });
    expect(within(parley).getByText("Change anything").tagName).toBe("B");
    expect(await within(parley).findByRole("region", { name: `Plan: ${SEARCH.title}` })).toBeTruthy();
    expect(await within(log).findByRole("region", { name: "File: jd.pdf" })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1, name: SEARCH.title })).toBeTruthy();
  });

  it("streams a reply in, then shows what the API stored", async () => {
    let page = 0;
    const api = setup({
      "GET /api/messages": () => {
        page++;
        const extra =
          page > 1
            ? [
                { ...USER_MSG, id: "m3", body: "Set the bar to 85", cards: [], created_at: today(9, 5) },
                { ...PLAN_MSG, id: "m4", body: "Done. I updated the line section.", created_at: today(9, 6) },
              ]
            : [];
        return { body: { messages: [USER_MSG, PLAN_MSG, ...extra], before: null } };
      },
      "POST /api/messages": {
        raw: sse([
          ["message", { id: "m4", speaker: "planner" }],
          ["status", { text: "Updating the plan" }],
          ["text", { delta: "Done. I updated " }],
          ["text", { delta: "the line section." }],
          ["card", { type: "plan", ref: "search:s1", key: "plan:search:s1" }],
          ["done", { id: "m4" }],
        ]),
      },
    });
    open();
    await screen.findByRole("region", { name: `Plan: ${SEARCH.title}` });
    const box = screen.getByLabelText("Message Parley");
    fireEvent.change(box, { target: { value: "Set the bar to 85" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByText("Done. I updated the line section.")).toBeTruthy();
    await waitFor(() => expect(screen.getAllByRole("article", { name: "Parley, Planner" })).toHaveLength(2));
    const sent = api.calls.find((c) => c.method === "POST" && c.path === "/api/messages");
    expect(sent?.body).toEqual({ search_id: "s1", body: "Set the bar to 85" });
    expect((box as HTMLTextAreaElement).value).toBe("");
    // The plan card was read again after the reply, since chat can change the brief.
    await waitFor(() => expect(api.calls.filter((c) => c.path === "/api/cards").length).toBeGreaterThan(1));
  });

  it("gives the message back when the API refuses it", async () => {
    setup({ "POST /api/messages": { status: 404, body: { detail: { code: "not_found", message: "That file wasn't found." } } } });
    open();
    const box = await screen.findByLabelText("Message Parley");
    fireEvent.change(box, { target: { value: "Try this" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect((await screen.findByText("That file wasn't found.")).getAttribute("role")).toBe("alert");
    expect((box as HTMLTextAreaElement).value).toBe("Try this");
  });

  it("resends the recruiter's message when a notice is retried", async () => {
    const notice = { type: "notice", ref: "log:n1", key: "notice:log:n1", level: "warning", text: "The model didn't answer.", fix: { verb: "retry", label: "Try again" }, resolved: false, search_id: "s1", message_id: "m1" };
    const failed = { ...PLAN_MSG, body: "", cards: [{ type: "notice", ref: "log:n1" }] };
    const api = setup(
      {
        "GET /api/cards": { body: [notice] },
        "POST /api/act": { body: { ...notice, resolved: true } },
        "POST /api/messages": { raw: sse([["message", { id: "m5", speaker: "planner" }], ["text", { delta: "Here it is." }], ["done", { id: "m5" }]]) },
      },
      [USER_MSG, failed],
    );
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api.calls.some((c) => c.method === "POST" && c.path === "/api/messages")).toBe(true));
    expect(api.calls.find((c) => c.path === "/api/act")?.body).toEqual({ verb: "retry", ref: "notice:log:n1", args: {} });
    expect(api.calls.find((c) => c.method === "POST" && c.path === "/api/messages")?.body).toEqual({ search_id: "s1", body: "Here's the payments role.", files: ["k1"] });
  });

  it("opens About this search from the chip and closes it with Escape", async () => {
    setup();
    open();
    const chip = await screen.findByRole("button", { name: /Senior Backend Engineer, Payments/, expanded: false });
    fireEvent.click(chip);
    const panel = await screen.findByRole("complementary", { name: "About this search" });
    expect(within(panel).getByText("Hire one engineer to own the ledger and payouts services this quarter.")).toBeTruthy();
    expect(within(panel).getByText("Payments or ledger systems")).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("complementary", { name: "About this search" })).toBeNull();
  });

  it("pauses a live search and resumes it", async () => {
    let status = "live";
    setup({
      "GET /api/searches/s1": () => ({ body: { ...SEARCH, status } }),
      "PATCH /api/searches/s1": (body) => {
        status = (body as { status: string }).status;
        return { body: { ...SEARCH, status } };
      },
    });
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Pause" }));
    fireEvent.click(await screen.findByRole("button", { name: "Resume" }));
    await screen.findByRole("button", { name: "Pause" });
    expect(status).toBe("live");
  });

  it("says when a search isn't there or the thread fails to load", async () => {
    setup({ "GET /api/searches/s1": { status: 404, body: { detail: { code: "not_found", message: "That search wasn't found." } } } });
    open();
    expect(await screen.findByRole("heading", { name: "Search not found" })).toBeTruthy();
    cleanup();
    setup({ "GET /api/messages": { status: 500, body: "boom" } });
    open();
    expect(await screen.findByText("The conversation couldn't be loaded.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("invites a description when the thread is empty", async () => {
    setup({}, []);
    open();
    expect(await screen.findByText("Nothing here yet.")).toBeTruthy();
    expect(screen.getByPlaceholderText("Reply to adjust the plan")).toBeTruthy();
  });
});

describe("New search", () => {
  it("creates a draft, opens its thread and sends the description there", async () => {
    let created = false;
    const api = setup({
      "POST /api/searches": () => {
        created = true;
        return { status: 201, body: { ...SEARCH, title: "New search", brief: {} } };
      },
      "GET /api/messages": () => ({ body: { messages: created ? [] : [], before: null } }),
      "POST /api/messages": { raw: sse([["message", { id: "m9", speaker: "planner" }], ["text", { delta: "Here's a plan." }], ["done", { id: "m9" }]]) },
    });
    open("/new");
    expect(await screen.findByRole("heading", { name: "New search", level: 1 })).toBeTruthy();
    const box = screen.getByLabelText("Job description");
    fireEvent.change(box, { target: { value: "Senior Backend Engineer at Northwind, Toronto." } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(window.location.pathname).toBe("/searches/s1"));
    await waitFor(() => expect(api.calls.some((c) => c.method === "POST" && c.path === "/api/messages")).toBe(true));
    expect(api.calls.find((c) => c.method === "POST" && c.path === "/api/messages")?.body).toEqual({
      search_id: "s1",
      body: "Senior Backend Engineer at Northwind, Toronto.",
    });
  });

  it("uploads an attachment first and sends its key", async () => {
    const api = setup({
      "POST /api/files": { status: 201, body: { key: "k7", name: "jd.txt", content_type: "text/plain", size: 9, pages: 1, text: "Job text" } },
      "POST /api/searches": { status: 201, body: { ...SEARCH, brief: {} } },
      "POST /api/messages": { raw: sse([["message", { id: "m9", speaker: "planner" }], ["done", { id: "m9" }]]) },
    });
    open("/new");
    const input = await screen.findByTestId("attach-input");
    await act(async () => {
      fireEvent.change(input, { target: { files: [new File(["Job text"], "jd.txt", { type: "text/plain" })] } });
    });
    const list = await screen.findByRole("list", { name: "Attached files" });
    await waitFor(() => expect(within(list).getByText("1 page")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(api.calls.some((c) => c.method === "POST" && c.path === "/api/messages")).toBe(true));
    expect(api.calls.find((c) => c.method === "POST" && c.path === "/api/messages")?.body).toEqual({ search_id: "s1", body: "", files: ["k7"] });
  });

  it("refuses a file it can't read before uploading it", async () => {
    const api = setup();
    open("/new");
    const input = await screen.findByTestId("attach-input");
    fireEvent.change(input, { target: { files: [new File(["x"], "jd.docx")] } });
    expect((await screen.findByRole("alert")).textContent).toBe("jd.docx isn't a PDF, CSV or text file. Attach a PDF, a .csv, a .txt or a .md file.");
    expect(api.calls.some((c) => c.path === "/api/files")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Remove jd.docx" }));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("says so when the search can't be created", async () => {
    setup({ "POST /api/searches": { status: 503, body: { detail: { code: "database_unavailable", message: "x" } } } });
    open("/new");
    const box = await screen.findByLabelText("Job description");
    fireEvent.change(box, { target: { value: "A role" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect((await screen.findByRole("alert")).textContent).toBe("Parley can't reach its database right now. Try again in a minute.");
    expect(window.location.pathname).toBe("/new");
  });
});
