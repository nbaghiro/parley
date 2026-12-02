import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { App } from "@/App";
import { mergeNewer } from "@/lib/api/activity";
import { resetSearches } from "@/lib/searches";
import { AVERY, fakeApi, type FakeHandler } from "@/test/fakeApi";
import { fakeDevAuth } from "@/test/fakeAuth";

let restore: Array<() => void> = [];

beforeEach(() => {
  resetSearches();
  restore.push(fakeDevAuth({ signedIn: true }).restore);
});

afterEach(() => {
  cleanup();
  restore.forEach((r) => r());
  restore = [];
  window.history.replaceState(null, "", "/");
});

const entry = (id: string, actor: string, text: string, at: string, over: Record<string, unknown> = {}) => ({
  id,
  actor,
  who: actor === "you" ? "You" : "Parley",
  verb: "message.sent",
  text,
  why: null,
  data: {},
  run_id: null,
  search_id: "s1",
  candidate_id: null,
  created_at: at,
  ...over,
});

function start(activity: FakeHandler) {
  const api = fakeApi({
    "GET /api/me": { body: AVERY },
    "GET /api/searches": { body: [{ id: "s1", title: "Payments", status: "running", needs: 0, status_line: "Running" }] },
    "GET /api/activity": activity,
    "GET /api/cards": { body: [] },
  });
  restore.push(api.restore);
  window.history.replaceState(null, "", "/activity");
  render(<App />);
  return api.calls;
}

describe("Activity", () => {
  it("lists what Parley and the recruiter did, newest first, by day, with the search", async () => {
    const today = new Date();
    today.setHours(9, 0, 0, 0);
    const earlier = new Date(today.getTime() + 3600_000);
    start(() => ({
      body: {
        entries: [
          entry("a2", "parley", "Sent the intro to Priya Raman", earlier.toISOString(), { candidate_id: "c1" }),
          entry("a1", "you", "Approved Priya Raman", today.toISOString(), { why: "From Needs you" }),
        ],
        before: null,
      },
    }));
    const day = await screen.findByRole("region", { name: "Today" });
    const rows = within(day).getAllByRole("listitem");
    expect(rows.map((r) => r.textContent)).toEqual([expect.stringContaining("ParleySent the intro to Priya Raman"), expect.stringContaining("YouApproved Priya Raman")]);
    expect(within(rows[1]!).getByText(/From Needs you/)).toBeTruthy();
    expect(within(rows[1]!).getByRole("link", { name: "Payments" }).getAttribute("href")).toBe("/searches/s1");
    fireEvent.click(within(rows[0]!).getByRole("button", { name: "Sent the intro to Priya Raman" }));
    await waitFor(() => expect(window.location.search).toBe("?candidate=c1"));
  });

  it("loads older rows, and says when there's nothing yet", async () => {
    const calls = start((_body, url) => ({
      body: url.searchParams.get("before")
        ? { entries: [entry("a0", "you", "Created Payments", "2026-11-01T10:00:00Z")], before: null }
        : { entries: [entry("a1", "you", "Started Payments", "2026-11-02T10:00:00Z")], before: "a1" },
    }));
    fireEvent.click(await screen.findByRole("button", { name: "Show older" }));
    expect(await screen.findByText("Created Payments")).toBeTruthy();
    expect(calls.some((c) => c.url.includes("before=a1"))).toBe(true);
    cleanup();
    start(() => ({ body: { entries: [], before: null } }));
    expect(await screen.findByText(/^Nothing yet\./)).toBeTruthy();
  });

  it("puts newer rows from a fresh read in front, without repeats", () => {
    const a = entry("a", "you", "A", "2026-11-02T10:00:00Z");
    const b = entry("b", "you", "B", "2026-11-03T10:00:00Z");
    expect(mergeNewer([a], [b, a]).map((e) => e.id)).toEqual(["b", "a"]);
  });
});
