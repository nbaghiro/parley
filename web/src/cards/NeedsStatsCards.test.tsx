import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CardOut } from "@/lib/api/conversation";
import { CardStore, relatedTo } from "@/lib/cards";
import { parseTab } from "@/lib/needs";

import { FIXTURES } from "./fixtures";
import { asNeedsCard, type NeedsCardData } from "./needs";
import { asStatsCard, type StatsCardData } from "./stats";
import { CardView } from "./registry";

afterEach(() => {
  cleanup();
  window.history.replaceState(null, "", "/");
});

function fixture(title: string): CardOut {
  const found = FIXTURES.find((f) => f.title === title);
  if (!found) throw new Error(title);
  return found.card;
}

describe("NeedsCard", () => {
  it("counts what's waiting with one line each, in amber, and never posts open", () => {
    const act = vi.fn();
    render(<CardView card={fixture("Needs you, waiting")} act={act} />);
    const card = screen.getByRole("region", { name: "Needs you" });
    expect(card.getAttribute("data-need")).toBe("true");
    expect(within(card).getByText("21 items")).toBeTruthy();
    const rows = within(card).getAllByRole("listitem");
    expect(rows.map((r) => r.getAttribute("data-need-line"))).toEqual(["handoffs", "replies", "drafts", "people", "proposals", "connections"]);
    expect(rows[3]!.textContent).toContain("12people to reviewIn Senior Backend Engineer, Payments and Engineering Manager, Fraud");

    fireEvent.click(within(card).getByRole("button", { name: "Open messages to approve" }));
    expect(window.location.pathname + window.location.search).toBe("/needs?tab=drafts");
    fireEvent.click(within(card).getByRole("button", { name: "Start review" }));
    expect(window.location.pathname + window.location.search).toBe("/needs");
    expect(act).not.toHaveBeenCalled();
  });

  it("says nothing is waiting, without amber or a review to start", () => {
    render(<CardView card={fixture("Needs you, nothing waiting")} act={vi.fn()} />);
    const card = screen.getByRole("region", { name: "Needs you" });
    expect(card.getAttribute("data-need")).toBeNull();
    expect(within(card).getByText("Nothing waiting")).toBeTruthy();
    expect(within(card).getByText(/^Nothing needs you right now\./)).toBeTruthy();
    expect(within(card).queryByRole("button", { name: "Start review" })).toBeNull();
  });
});

describe("StatsCard", () => {
  it("draws a search's funnel, reply rate and trend", () => {
    render(<CardView card={fixture("Stats, one search")} act={vi.fn()} />);
    const card = screen.getByRole("region", { name: "Pipeline" });
    expect(within(card).getByText("29% reply rate")).toBeTruthy();
    expect(within(card).getByText("Senior Backend Engineer, Payments")).toBeTruthy();
    const funnel = within(card).getByRole("list", { name: "Funnel" });
    expect(within(funnel).getAllByRole("listitem").map((r) => r.textContent)).toEqual([
      "Sourced214",
      "Qualified61",
      "Contacted41",
      "Replied12",
      "Interested5",
      "Handed off2",
    ]);
    expect(within(card).getByRole("img", { name: "12 replies in the last 12 days" })).toBeTruthy();
  });

  it("lists every search with its numbers, and a row opens the search", () => {
    render(<CardView card={fixture("Stats, every search")} act={vi.fn()} />);
    const card = screen.getByRole("region", { name: "Pipeline" });
    expect(within(card).getByText("All searches")).toBeTruthy();
    const rows = within(card).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    expect(rows[1]!.textContent).toContain("Product Designer");
    expect(within(rows[1]!).getByText("Paused")).toBeTruthy();
    expect(rows[0]!.textContent).toContain("29%");
    fireEvent.click(within(rows[0]!).getByText("41"));
    expect(window.location.pathname).toBe("/searches/fixture-live");
  });

  it("says there's nothing to count yet", () => {
    render(<CardView card={fixture("Stats, nothing yet")} act={vi.fn()} />);
    expect(screen.getByText("Nothing to count yet. The numbers start once people are sourced.")).toBeTruthy();
  });
});

describe("a type the API can't build yet", () => {
  it("shows as a link even when the web knows the type", async () => {
    const store = new CardStore(() =>
      Promise.resolve([{ type: "unavailable", ref: "search:s1", key: "stats:search:s1", data: { reason: "unsupported", card_type: "stats" } }]),
    );
    store.request("stats:search:s1");
    await store.flush();
    const state = store.get("stats:search:s1");
    if (state.status !== "ready") throw new Error(state.status);
    render(<CardView card={state.card} act={vi.fn()} />);
    expect(screen.getByRole("link", { name: "Pipeline" }).getAttribute("href")).toBe("/searches/s1");
    expect(screen.getByText("This card can't be shown here yet.")).toBeTruthy();
  });
});

describe("counts that follow actions", () => {
  it("reads the needs card again after a connection is fixed or a suggestion answered", () => {
    expect(relatedTo("connection", "needs:user:u1")).toBe(true);
    expect(relatedTo("connection", "stats:user:u1")).toBe(false);
    expect(relatedTo("proposal", "needs:user:u1")).toBe(true);
    expect(relatedTo("proposal", "plan:search:s1")).toBe(true);
    expect(relatedTo("proposal", "person:candidate:c1")).toBe(false);
  });

  it("opens Needs you on the tab the URL names", () => {
    expect(parseTab("people")).toBe("people");
    expect(parseTab("connections")).toBe("connections");
    expect(parseTab("checks")).toBe("all");
    expect(parseTab("nonsense")).toBe("all");
    expect(parseTab(null)).toBe("all");
  });
});

/* Every key of the generated types, listed so that adding or renaming a field in the API (and
   running `make gen-api`) breaks this file until the fixtures follow. */
const NEEDS_KEYS = ["type", "key", "ref", "search_id", "search_title", "total", "groups"] as const satisfies readonly (keyof NeedsCardData)[];
const STATS_KEYS = [
  "type",
  "key",
  "ref",
  "scope",
  "search_id",
  "title",
  "status",
  "since",
  "funnel",
  "reply_rate",
  "days",
  "trend",
  "sent_trend",
  "today",
  "searches",
] as const satisfies readonly (keyof StatsCardData)[];
type Exhaustive<Listed, All> = [Exclude<All, Listed>] extends [never] ? true : never;
const needsListed: Exhaustive<(typeof NEEDS_KEYS)[number], keyof NeedsCardData> = true;
const statsListed: Exhaustive<(typeof STATS_KEYS)[number], keyof StatsCardData> = true;

describe("the gallery's needs and stats fixtures", () => {
  it("have exactly the API's shape", () => {
    expect([needsListed, statsListed]).toEqual([true, true]);
    const needs = FIXTURES.filter((f) => f.card.type === "needs");
    const stats = FIXTURES.filter((f) => f.card.type === "stats");
    expect(needs.length).toBeGreaterThan(0);
    expect(stats.length).toBeGreaterThan(0);
    for (const f of needs) {
      expect(asNeedsCard(f.card.data), f.title).not.toBeNull();
      expect(Object.keys(f.card.data as object).sort(), f.title).toEqual([...NEEDS_KEYS].sort());
      const groups = (f.card.data as NeedsCardData).groups;
      for (const g of groups) expect(Object.keys(g).sort(), f.title).toEqual(["count", "first", "key", "label", "line"]);
      // Every group comes back, empty or not, as app/decisions.py's GROUPS.
      expect(groups.map((g) => g.key), f.title).toEqual(["handoffs", "replies", "drafts", "people", "proposals", "connections"]);
    }
    for (const f of stats) {
      const data = asStatsCard(f.card.data);
      expect(data, f.title).not.toBeNull();
      expect(Object.keys(f.card.data as object).sort(), f.title).toEqual([...STATS_KEYS].sort());
      const funnelKeys = ["contacted", "handed_off", "interested", "qualified", "replied", "sourced"];
      expect(Object.keys(data!.funnel).sort(), f.title).toEqual(funnelKeys);
      for (const s of data!.searches) expect(Object.keys(s.funnel).sort(), f.title).toEqual(funnelKeys);
      expect(data!.days, f.title).toHaveLength(data!.trend.length);
      expect(data!.sent_trend, f.title).toHaveLength(data!.trend.length);
    }
  });
});
