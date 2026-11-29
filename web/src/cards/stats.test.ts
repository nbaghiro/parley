import { describe, expect, it } from "vitest";

import { asStatsCard, barWidth, funnelRows, isEmpty, searchRow, trendLabel, trendOf, type StatsCardData } from "./stats";

const FUNNEL = { sourced: 40, qualified: 12, contacted: 10, replied: 3, interested: 1, handed_off: 1 };

function stats(over: Partial<StatsCardData> = {}): StatsCardData {
  return {
    type: "stats",
    key: "stats:user:u1",
    ref: "user:u1",
    scope: "user",
    search_id: null,
    title: "All searches",
    status: null,
    since: null,
    funnel: FUNNEL,
    reply_rate: 30,
    days: [],
    trend: [],
    sent_trend: [],
    today: { sent: 0, replies: 0, added: 0 },
    searches: [],
    ...over,
  };
}

describe("funnelRows", () => {
  it("is the API's six steps in order, with no Approved step", () => {
    expect(funnelRows(FUNNEL)).toEqual([
      { key: "sourced", label: "Sourced", count: 40 },
      { key: "qualified", label: "Qualified", count: 12 },
      { key: "contacted", label: "Contacted", count: 10 },
      { key: "replied", label: "Replied", count: 3 },
      { key: "interested", label: "Interested", count: 1 },
      { key: "handed_off", label: "Handed off", count: 1 },
    ]);
  });
});

describe("trendOf", () => {
  it("is always 12 days, padded in front and cut to the latest", () => {
    expect(trendOf([1, 2])).toEqual([0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 2]);
    expect(trendOf(Array.from({ length: 14 }, (_, i) => i))).toEqual([2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]);
  });
  it("says how many replies it holds", () => {
    expect(trendLabel([0, 1, 0])).toBe("1 reply in the last 12 days");
    expect(trendLabel([2, 1])).toBe("3 replies in the last 12 days");
  });
});

describe("asStatsCard", () => {
  it("takes the API's shape", () => {
    const card = stats({
      searches: [{ search_id: "s1", title: "Data Engineer", status: "paused", funnel: FUNNEL, reply_rate: 30, trend: [] }],
    });
    expect(asStatsCard(card)).toBe(card);
    expect(searchRow(card.searches[0]!)).toEqual({ qualified: 12, contacted: 10, replied: 3 });
  });

  it("refuses a funnel with a missing or renamed step", () => {
    expect(asStatsCard(stats({ funnel: { sourced: 1, proposed: 1, approved: 1, contacted: 1, replied: 0 } as never }))).toBeNull();
    expect(asStatsCard({ scope: "user", title: "x", funnel: FUNNEL, trend: [] })).toBeNull();
    expect(asStatsCard(null)).toBeNull();
  });
});

describe("isEmpty", () => {
  it("is empty when every step is zero and there are no searches", () => {
    const zero = { sourced: 0, qualified: 0, contacted: 0, replied: 0, interested: 0, handed_off: 0 };
    expect(isEmpty(stats({ funnel: zero }))).toBe(true);
    expect(isEmpty(stats())).toBe(false);
  });
});

describe("barWidth", () => {
  it("scales to the first row and keeps a sliver for zero", () => {
    expect(barWidth(20, 40)).toBe(50);
    expect(barWidth(0, 40)).toBe(2);
    expect(barWidth(5, 0)).toBe(2);
    expect(barWidth(50, 40)).toBe(100);
  });
});
