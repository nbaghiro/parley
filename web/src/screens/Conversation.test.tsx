import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { App } from "@/App";
import { FIXTURES, fixturePerson } from "@/cards/fixtures";
import { cardStore } from "@/lib/cards";
import { resetSearches } from "@/lib/searches";
import { AVERY, fakeApi, type FakeHandler, type FakeReply } from "@/test/fakeApi";
import { fakeDevAuth } from "@/test/fakeAuth";

let restore: (() => void) | undefined;
let undo: (() => void) | undefined;

const person = { ...(fixturePerson("fixture-maya").data as object), search_title: "Senior Backend Engineer, Payments", stage: "replied", type: "person", key: "person:candidate:c1", ref: "candidate:c1" };
const replyData = FIXTURES.find((f) => f.title === "Reply, with an answer drafted")!.card.data as Record<string, unknown>;
const reply = { ...replyData, candidate: { ...(replyData.candidate as object), id: "c1", name: "Maya Okafor" }, answer: { ...(replyData.answer as object), message_id: "a1" }, type: "reply", key: "reply:message:r1", ref: "message:r1" };
const followUp = { ...(FIXTURES.find((f) => f.title === "Draft, intro email")!.card.data as object), step: "Follow-up", type: "draft", key: "draft:message:f1", ref: "message:f1" };

const MESSAGES = [
  { id: "m1", search_id: "s1", candidate_id: "c1", channel: "email", speaker: "writer", subject: "Ledger work at Northwind", body: "Hi Maya, your ledger work stood out.", cards: [], status: "sent", sent_at: "2026-11-18T15:00:00Z", created_at: "2026-11-18T14:00:00Z" },
  { id: "m2", search_id: "s1", candidate_id: "c1", channel: "linkedin", speaker: "writer", subject: null, body: "Hi Maya, following up here.", cards: [], status: "sent", sent_at: "2026-11-21T15:00:00Z", created_at: "2026-11-21T14:00:00Z" },
  { id: "r1", search_id: "s1", candidate_id: "c1", channel: "email", speaker: "candidate", subject: "Re: Ledger work at Northwind", body: "What does on-call look like?", cards: [], status: null, created_at: "2026-11-22T15:00:00Z" },
  { id: "a1", search_id: "s1", candidate_id: "c1", channel: "email", speaker: "writer", subject: "Re: Ledger work at Northwind", body: "One week in six.", cards: [], status: "draft", created_at: "2026-11-22T15:05:00Z" },
  { id: "f1", search_id: "s1", candidate_id: "c1", channel: "email", speaker: "writer", subject: "Checking in", body: "Hi again.", cards: [], status: "draft", created_at: "2026-11-22T15:06:00Z" },
];

function start(path: string, cards: FakeHandler | FakeReply, messages: FakeHandler | FakeReply) {
  const api = fakeApi({
    "GET /api/me": { body: AVERY },
    "GET /api/searches": { body: [] },
    "GET /api/messages": messages,
    "GET /api/cards": cards,
  });
  restore = api.restore;
  undo = fakeDevAuth({ signedIn: true }).restore;
  window.history.replaceState(null, "", path);
  render(<App />);
  return api.calls;
}

const allCards: FakeHandler = (_body, url) => ({
  body: url.searchParams.getAll("ref").map((ref) => [person, reply, followUp].find((c) => c.key === ref)).filter(Boolean),
});

beforeEach(() => {
  resetSearches();
  cardStore.reset();
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  restore?.();
  undo?.();
  window.history.replaceState(null, "", "/");
});

describe("the candidate conversation", () => {
  it("shows the letters, a line where the channel changes, the reply card and the other drafts", async () => {
    start("/candidates/c1", allCards, { body: { messages: MESSAGES, before: null } });
    const list = await screen.findByRole("list", { name: "Messages with Maya Okafor" });
    const letters = within(list).getAllByRole("article");
    expect(letters).toHaveLength(3);
    expect(letters[0]!.getAttribute("aria-label")).toMatch(/^Avery Chen, Email/);
    expect(within(letters[0]!).getByText("written by Writer, approved by you")).toBeTruthy();
    expect(letters[2]!.getAttribute("aria-label")).toMatch(/^Maya Okafor, Email/);
    expect(within(list).getAllByRole("separator").map((s) => s.textContent)).toEqual(["Switched to LinkedIn", "Switched to email"]);

    const waiting = screen.getByRole("region", { name: "Waiting on you" });
    expect(await within(waiting).findByRole("region", { name: "Maya Okafor replied" })).toBeTruthy();
    // The answer shows once, on the reply card; the follow-up shows as its own draft.
    await within(waiting).findByRole("region", { name: "Follow-up email to Maya Okafor" });
    expect(within(waiting).getAllByRole("region").filter((r) => r.getAttribute("data-card") === "draft")).toHaveLength(1);
    // The reply card doesn't link to the page it's on.
    expect(within(waiting).queryByRole("link", { name: "Open conversation" })).toBeNull();
  });

  it("shows the person panel and closes it from the chip", async () => {
    start("/candidates/c1", allCards, { body: { messages: MESSAGES, before: null } });
    const panel = await screen.findByRole("complementary", { name: "Maya Okafor" });
    expect(within(panel).getByText("Fit for Senior Backend Engineer, Payments")).toBeTruthy();
    expect(within(panel).getByText("Not found yet")).toBeTruthy();
    expect(within(panel).getByRole("link", { name: "Open profile" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Maya Okafor/, expanded: true }));
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "Maya Okafor" })).toBeNull());
    expect(localStorage.getItem("parley.person.open")).toBe("0");
  });

  it("says when nothing has gone to the person yet", async () => {
    start("/candidates/c1", allCards, { body: { messages: [], before: null } });
    expect(await screen.findByText("Nothing has gone to Maya yet.")).toBeTruthy();
  });

  it("says when the person can't be found", async () => {
    start("/candidates/gone", { body: [{ type: "unavailable", key: "person:candidate:gone", ref: "candidate:gone", reason: "not_found" }] }, { status: 404, body: { detail: "Not Found" } });
    expect(await screen.findByRole("heading", { name: "Candidate not found" })).toBeTruthy();
  });

  it("says when the messages can't be loaded, and tries again", async () => {
    let fail = true;
    start("/candidates/c1", allCards, () => (fail ? { status: 500, body: { detail: "boom" } } : { body: { messages: MESSAGES, before: null } }));
    const retry = await screen.findByRole("button", { name: "Try again" });
    fail = false;
    fireEvent.click(retry);
    expect(await screen.findByRole("list", { name: "Messages with Maya Okafor" })).toBeTruthy();
  });
});
