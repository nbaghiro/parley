import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { App } from "@/App";
import { fixturePerson } from "@/cards/fixtures";
import { cardStore } from "@/lib/cards";
import { resetSearches } from "@/lib/searches";
import { AVERY, fakeApi, type FakeHandler, type FakeReply } from "@/test/fakeApi";
import { fakeDevAuth } from "@/test/fakeAuth";

let restore: (() => void) | undefined;
let undo: (() => void) | undefined;

function start(path: string, cards: FakeHandler | FakeReply, act?: FakeHandler) {
  const api = fakeApi({
    "GET /api/me": { body: AVERY },
    "GET /api/searches": { body: [] },
    "GET /api/messages": { body: { messages: [], before: null } },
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
});
