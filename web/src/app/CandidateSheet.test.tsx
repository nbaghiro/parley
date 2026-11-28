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

function start(path: string, cards: FakeHandler | FakeReply, act?: FakeHandler, messages: FakeHandler | FakeReply = { body: { messages: [], before: null } }) {
  const api = fakeApi({
    "GET /api/me": { body: AVERY },
    "GET /api/searches": { body: [] },
    "GET /api/messages": messages,
    "GET /api/cards": cards,
    ...(act ? { "POST /api/act": act } : {}),
  });
  restore = api.restore;
  undo = fakeDevAuth({ signedIn: true }).restore;
  window.history.replaceState(null, "", path);
  render(<App />);
  return api.calls;
}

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

const maya = () => {
  const card = fixturePerson("fixture-maya");
  return { ...(card.data as object), key: "person:candidate:c1", ref: "candidate:c1", type: "person" };
};

describe("the candidate sheet", () => {
  it("opens from ?candidate=, approves, and closes with Escape", async () => {
    const calls = start("/settings?candidate=c1", { body: [maya()] }, () => ({
      body: { ...maya(), stage: "approved", proposed: false },
    }));
    const sheet = await screen.findByRole("dialog", { name: "Candidate" });
    expect(await within(sheet).findByRole("heading", { name: "Maya Okafor", level: 2 })).toBeTruthy();
    expect(calls.find((c) => c.path === "/api/cards")).toBeTruthy();

    fireEvent.click(within(sheet).getByRole("button", { name: "Approve" }));
    await within(sheet).findByText("Approved Maya Okafor.");
    expect(calls.find((c) => c.path === "/api/act")?.body).toEqual({ verb: "approve", ref: "person:candidate:c1", args: {} });
    expect(within(sheet).getByText("Approved", { selector: "span" })).toBeTruthy();

    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(window.location.search).toBe("");
  });

  it("says when the person can't be found, and offers Try again when loading fails", async () => {
    start("/settings?candidate=gone", {
      body: [{ type: "unavailable", key: "person:candidate:gone", ref: "candidate:gone", card_type: "person", reason: "not_found", message: "This item couldn't be found. It may have been deleted." }],
    });
    const sheet = await screen.findByRole("dialog", { name: "Candidate" });
    expect(await within(sheet).findByText("This item couldn't be found. It may have been deleted.")).toBeTruthy();
    fireEvent.click(within(sheet).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    cleanup();
    restore?.();
    undo?.();
    cardStore.reset();

    let fail = true;
    start("/settings?candidate=c1", () => (fail ? { status: 500, body: { detail: "boom" } } : { body: [maya()] }));
    const again = await screen.findByRole("dialog", { name: "Candidate" });
    const retry = await within(again).findByRole("button", { name: "Try again" });
    fail = false;
    fireEvent.click(retry);
    expect(await within(again).findByRole("heading", { name: "Maya Okafor", level: 2 })).toBeTruthy();
  });

  it("shows the drafts waiting for this person and what was sent, and approves a draft there", async () => {
    const intro = FIXTURES.find((f) => f.title === "Draft, intro email")!.card;
    const draft = { ...(intro.data as object), type: "draft", key: "draft:message:m2", ref: "message:m2" };
    const messages = [
      { id: "m1", search_id: "s1", candidate_id: "c1", channel: "email", speaker: "writer", subject: "First note", body: "Hi", cards: [], status: "sent", sent_at: "2026-11-18T10:00:00Z", created_at: "2026-11-18T10:00:00Z" },
      { id: "r1", search_id: "s1", candidate_id: "c1", channel: "email", speaker: "candidate", subject: null, body: "Tell me more", cards: [], status: null, created_at: "2026-11-19T10:00:00Z" },
      { id: "m2", search_id: "s1", candidate_id: "c1", channel: "email", speaker: "writer", subject: "Ledger work at Northwind", body: "Hi Maya", cards: [], status: "draft", created_at: "2026-11-20T10:00:00Z" },
    ];
    const calls = start(
      "/settings?candidate=c1",
      (_body, url) => ({ body: url.searchParams.getAll("ref").map((ref) => (ref.startsWith("draft:") ? draft : { ...maya(), stage: "approved", proposed: false })) }),
      (body) => ({ body: { ...draft, status: "approved", due_at: new Date(Date.now() + 3600_000).toISOString(), ref: (body as { ref: string }).ref.slice(6) } }),
      (_body, url) => ({ body: url.searchParams.get("candidate") === "c1" ? { messages, before: null } : { messages: [], before: null } }),
    );
    const sheet = await screen.findByRole("dialog", { name: "Candidate" });
    const card = await within(sheet).findByRole("region", { name: "Intro email to Maya Okafor" });
    const outreach = within(sheet).getByRole("region", { name: "Outreach" });
    const past = within(outreach).getByRole("list", { name: "Sent and received" });
    expect(within(past).getByText("First note")).toBeTruthy();
    expect(within(past).getByText("Tell me more")).toBeTruthy();
    expect(within(past).getByText("Maya")).toBeTruthy();

    // Escape while editing the draft closes the editor, not the sheet.
    fireEvent.keyDown(card, { key: "e" });
    const box = within(card).getByLabelText("Message");
    fireEvent.keyDown(box, { key: "Escape" });
    await waitFor(() => expect(within(card).queryByRole("form", { name: "Edit draft" })).toBeNull());
    expect(screen.getByRole("dialog", { name: "Candidate" })).toBeTruthy();
    fireEvent.click(within(card).getByRole("button", { name: "Edit" }));
    expect(within(card).getByRole("form", { name: "Edit draft" })).toBeTruthy();
    fireEvent.click(within(card).getByRole("button", { name: "Cancel" }));

    // A in the sheet approves the draft that has focus, not the person.
    card.focus();
    fireEvent.keyDown(card, { key: "a" });
    await waitFor(() => expect(calls.find((c) => c.path === "/api/act")?.body).toEqual({ verb: "approve", ref: "draft:message:m2", args: {} }));
    await waitFor(() => expect(within(card).getByTestId("draft-status").textContent).toMatch(/^Approved\. Sends /));
  });

  it("says when there's nothing drafted for this person yet", async () => {
    start("/settings?candidate=c1", { body: [maya()] });
    const sheet = await screen.findByRole("dialog", { name: "Candidate" });
    expect(await within(sheet).findByText("Nothing drafted or sent yet. Parley drafts an intro after you approve someone.")).toBeTruthy();
  });
});
