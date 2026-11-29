import { act as flush, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { App } from "@/App";
import { FIXTURES, fixturePerson } from "@/cards/fixtures";
import { cardStore } from "@/lib/cards";
import { resetSearches } from "@/lib/searches";
import { AVERY, fakeApi, type FakeHandler, type FakeReply } from "@/test/fakeApi";
import { fakeDevAuth } from "@/test/fakeAuth";

let restore: (() => void) | undefined;
let undo: (() => void) | undefined;

function data(title: string): Record<string, unknown> {
  return FIXTURES.find((f) => f.title === title)!.card.data as Record<string, unknown>;
}

const REPLY = { ...data("Reply, with an answer drafted"), type: "reply", ref: "message:r1", key: "reply:message:r1" };
const DRAFT = { ...data("Draft, intro email"), type: "draft", ref: "message:d1", key: "draft:message:d1" };
const PEOPLE = { ...data("People, proposed"), type: "people", ref: "search:s1:proposed", key: "people:search:s1:proposed" };
const person = (id: string, over: Record<string, unknown> = {}) => ({ ...(fixturePerson(id).data as object), type: "person", ref: `candidate:${id}`, key: `person:candidate:${id}`, ...over });
const MAYA = person("fixture-maya");
const DANIEL = person("fixture-daniel");

function start(needs: FakeHandler | FakeReply, act?: FakeHandler, path = "/needs") {
  const cards = [REPLY, DRAFT, PEOPLE, MAYA, DANIEL];
  const api = fakeApi({
    "GET /api/me": { body: AVERY },
    "GET /api/searches": { body: [{ id: "s1", title: "Senior Backend Engineer, Payments", status: "live", needs: 3 }] },
    "GET /api/needs": needs,
    "GET /api/cards": (_body, url) => ({ body: url.searchParams.getAll("ref").map((ref) => cards.find((c) => c.key === ref)).filter(Boolean) }),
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

/* The shape GET /api/needs answers with (api/app/routes/needs.py): groups of cards, each with
   its data, and the people waiting as person cards. */
const GROUPS = {
  total: 4,
  groups: [
    { key: "replies", label: "Replies", count: 1, items: [{ key: REPLY.key, type: "reply", ref: REPLY.ref, search_id: "s1", search_title: "Senior Backend Engineer, Payments", data: REPLY }] },
    {
      key: "people",
      label: "People to review",
      count: 2,
      items: [MAYA, DANIEL].map((p) => ({ key: p.key, type: "person", ref: p.ref, search_id: "s1", search_title: "Senior Backend Engineer, Payments", data: p })),
    },
    { key: "drafts", label: "Messages to approve", count: 1, items: [{ key: DRAFT.key, type: "draft", ref: DRAFT.ref, search_id: "s1", search_title: "Senior Backend Engineer, Payments", data: DRAFT }] },
    { key: "handoffs", label: "Handed to you", count: 0, items: [] },
    { key: "notices", label: "Checks", count: 0, items: [] },
  ],
};

describe("Needs you", () => {
  it("opens on the tab the needs card's Open asked for, even when nothing of that kind waits", async () => {
    start({ body: GROUPS }, undefined, "/needs?tab=messages");
    await screen.findByRole("region", { name: "Intro email to Maya Okafor" });
    const tabs = screen.getByRole("tablist", { name: "Kinds" });
    expect(within(tabs).getByRole("tab", { name: /Messages/ }).getAttribute("aria-selected")).toBe("true");
    expect(document.querySelectorAll("[data-review-item]")).toHaveLength(1);
    cleanup();
    restore?.();
    undo?.();

    start({ body: GROUPS }, undefined, "/needs?tab=checks");
    const checks = await screen.findByRole("tab", { name: /Checks/ });
    expect(checks.getAttribute("aria-selected")).toBe("true");
    expect(await screen.findByText("Nothing in checks right now.")).toBeTruthy();
  });

  it("stacks what's waiting with tabs, progress and the search each belongs to", async () => {
    start({ body: GROUPS });
    expect(await screen.findByRole("heading", { name: "Needs you", level: 1 })).toBeTruthy();
    await screen.findByRole("region", { name: "Fatima Haddad replied" });
    const tabs = screen.getByRole("tablist", { name: "Kinds" });
    expect(within(tabs).getAllByRole("tab").map((t) => t.textContent)).toEqual(["All4", "Replies1", "People2", "Messages1"]);
    expect(screen.getByTestId("needs-progress").textContent).toBe("0 of 4 cleared");
    // Replies come first.
    const items = document.querySelectorAll("[data-review-item]");
    expect(items[0]!.getAttribute("data-review-item")).toBe("reply:message:r1");
    expect(within(items[0] as HTMLElement).getByRole("link", { name: "Senior Backend Engineer, Payments" })).toBeTruthy();

    fireEvent.click(within(tabs).getByRole("tab", { name: /Messages/ }));
    await waitFor(() => expect(document.querySelectorAll("[data-review-item]")).toHaveLength(1));
    expect(screen.getByRole("region", { name: "Intro email to Maya Okafor" })).toBeTruthy();
  });

  it("moves with J and K, sends with A, marks the card done and moves on", async () => {
    let after = false;
    const calls = start(
      () => ({ body: after ? { groups: GROUPS.groups.filter((g) => g.key !== "replies") } : GROUPS }),
      (body) => {
        after = true;
        return { body: { ...REPLY, state: "answered", answer: { ...((REPLY as Record<string, unknown>).answer as object), status: "approved", due_at: new Date(Date.now() + 600_000).toISOString() }, ref: (body as { ref: string }).ref.slice(6) } };
      },
    );
    const reply = await screen.findByRole("region", { name: "Fatima Haddad replied" });
    await screen.findByRole("region", { name: "Intro email to Maya Okafor" });

    fireEvent.keyDown(document.body, { key: "j" });
    expect(document.activeElement).toBe(reply);
    fireEvent.keyDown(document.activeElement!, { key: "j" });
    const maya = screen.getByRole("region", { name: "Candidate: Maya Okafor" });
    expect(document.activeElement).toBe(maya);
    fireEvent.keyDown(document.activeElement!, { key: "k" });
    expect(document.activeElement).toBe(reply);

    fireEvent.keyDown(reply, { key: "a" });
    await waitFor(() => expect(calls.find((c) => c.path === "/api/act")?.body).toEqual({ verb: "send_answer", ref: "reply:message:r1", args: {} }));
    await waitFor(() => expect(screen.getByTestId("needs-progress").textContent).toBe("1 of 4 cleared"));
    expect(document.querySelector('[data-review-item="reply:message:r1"]')!.getAttribute("data-cleared")).toBe("true");
    // Focus moves to the next card still waiting.
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("region", { name: "Candidate: Maya Okafor" })));
  });

  it("approves the focused person with A and skips the next with S", async () => {
    const calls = start({ body: GROUPS }, (body) => {
      const { verb, ref } = body as { verb: string; ref: string };
      const base = ref.endsWith("fixture-maya") ? MAYA : DANIEL;
      return { body: { ...base, stage: verb === "approve" ? "approved" : "skipped", proposed: false, can_approve: false, can_skip: false } };
    });
    await screen.findByRole("region", { name: "Intro email to Maya Okafor" });
    fireEvent.keyDown(document.body, { key: "j" });
    fireEvent.keyDown(document.activeElement!, { key: "j" });
    fireEvent.keyDown(document.activeElement!, { key: "a" });
    await waitFor(() => expect(calls.filter((c) => c.path === "/api/act").map((c) => c.body)).toEqual([{ verb: "approve", ref: "person:candidate:fixture-maya", args: {} }]));
    fireEvent.keyDown(document.activeElement!, { key: "j" });
    expect(document.activeElement).toBe(screen.getByRole("region", { name: "Candidate: Daniel Reyes" }));
    fireEvent.keyDown(document.activeElement!, { key: "s" });
    await waitFor(() => expect(calls.filter((c) => c.path === "/api/act")).toHaveLength(2));
    expect(calls.filter((c) => c.path === "/api/act")[1]!.body).toEqual({ verb: "skip", ref: "person:candidate:fixture-daniel", args: {} });
  });

  it("approves the focused person on a people card with A", async () => {
    const calls = start({ body: { groups: [{ key: "people", items: [{ type: "people", ref: "search:s1:proposed", search_id: "s1" }] }] } }, () => ({ body: PEOPLE }));
    await screen.findByRole("region", { name: "6 proposed people" });
    fireEvent.keyDown(document.body, { key: "j" });
    expect((document.activeElement as HTMLElement).dataset.row).toBe("fixture-maya");
    fireEvent.keyDown(document.activeElement!, { key: "a" });
    await waitFor(() => expect(calls.find((c) => c.path === "/api/act")?.body).toEqual({ verb: "approve", ref: "people:search:s1:proposed", args: { candidate_ids: ["fixture-maya"] } }));
  });

  it("hands A to the first card when nothing has focus", async () => {
    const calls = start({ body: GROUPS }, () => ({ body: REPLY }));
    await screen.findByRole("region", { name: "Fatima Haddad replied" });
    await flush(async () => {
      fireEvent.keyDown(document.body, { key: "a" });
    });
    await waitFor(() => expect(calls.find((c) => c.path === "/api/act")?.body).toMatchObject({ verb: "send_answer" }));
  });

  it("says when nothing needs you", async () => {
    start({ body: { groups: [] } });
    expect(await screen.findByText("Nothing needs you right now.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Go to Today" })).toBeTruthy();
  });

  it("says when the list can't be loaded, and tries again", async () => {
    let fail = true;
    start(() => (fail ? { status: 500, body: { detail: "boom" } } : { body: GROUPS }));
    const retry = await screen.findByRole("button", { name: "Try again" });
    expect(screen.getByRole("alert")).toBeTruthy();
    fail = false;
    fireEvent.click(retry);
    expect(await screen.findByRole("region", { name: "Fatima Haddad replied" })).toBeTruthy();
  });
});
