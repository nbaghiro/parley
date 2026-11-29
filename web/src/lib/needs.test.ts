import { describe, expect, it } from "vitest";

import { inTab, mergeReview, nextWaiting, progressLabel, step, toNeeds, visibleTabs, type NeedItem } from "./needs";

describe("toNeeds", () => {
  it("reads groups with items and sorts replies first", () => {
    const needs = toNeeds({
      groups: [
        { key: "people", count: 3, items: [{ type: "people", ref: "search:s1:proposed", search_title: "Payments" }] },
        { key: "drafts", items: [{ type: "draft", ref: "message:m1", search_id: "s1" }] },
        { key: "replies", items: [{ type: "reply", ref: "message:m2" }] },
        { key: "handoffs", items: [{ type: "person", ref: "candidate:c3" }] },
        { key: "notices", items: [{ type: "notice", ref: "log:l1" }] },
      ],
    });
    expect(needs.items.map((i) => i.key)).toEqual(["reply:message:m2", "people:search:s1:proposed", "draft:message:m1", "person:candidate:c3", "notice:log:l1"]);
    expect(needs.items[1]).toMatchObject({ kind: "people", searchId: "s1", searchTitle: "Payments" });
    expect(needs.items[3]!.kind).toBe("handoffs");
    expect(needs.counts).toEqual({ people: 3, messages: 1, replies: 1, handoffs: 1, checks: 1 });
    expect(needs.total).toBe(7);
  });

  it("reads an object of arrays, with card data alongside", () => {
    const needs = toNeeds({
      people: [{ type: "people", ref: "search:s1:proposed", data: { total: 2, rows: [{}, {}] } }],
      drafts: [{ card: { type: "draft", ref: "message:m1", data: { search_id: "s2", subject: "Hi" } } }],
      replies: [],
      total: 9,
    });
    expect(needs.items).toHaveLength(2);
    expect(needs.items[0]!.card?.key).toBe("people:search:s1:proposed");
    expect(needs.items[1]).toMatchObject({ kind: "messages", searchId: "s2" });
    expect(needs.counts.people).toBe(2);
    expect(needs.total).toBe(9);
  });

  it("reads a bare list by card type and key, and drops duplicates and junk", () => {
    const needs = toNeeds([{ key: "reply:message:m1" }, { type: "draft", ref: "message:m2" }, { type: "draft", ref: "message:m2" }, "nope", {}]);
    expect(needs.items.map((i) => [i.key, i.kind])).toEqual([
      ["reply:message:m1", "replies"],
      ["draft:message:m2", "messages"],
    ]);
  });

  it("is empty for an empty or odd body", () => {
    expect(toNeeds({}).items).toEqual([]);
    expect(toNeeds(null).total).toBe(0);
  });
});

function item(key: string, kind: NeedItem["kind"] = "messages"): NeedItem {
  const [type, ...rest] = key.split(":");
  return { key, type: type!, ref: rest.join(":"), kind, searchId: null, searchTitle: "", card: null };
}

describe("the review list", () => {
  it("keeps items in place, adds new ones at the end and reports what cleared", () => {
    const { items, cleared } = mergeReview([item("draft:message:a"), item("draft:message:b")], [item("draft:message:b"), item("reply:message:c", "replies")]);
    expect(items.map((i) => i.key)).toEqual(["draft:message:a", "draft:message:b", "reply:message:c"]);
    expect([...cleared]).toEqual(["draft:message:a"]);
  });

  it("filters by tab and shows tabs for the kinds present", () => {
    const list = [item("draft:message:a"), item("reply:message:b", "replies")];
    expect(list.filter((i) => inTab(i, "replies")).map((i) => i.key)).toEqual(["reply:message:b"]);
    expect(list.filter((i) => inTab(i, "all"))).toHaveLength(2);
    expect(visibleTabs(list)).toEqual(["all", "replies", "messages"]);
  });

  it("moves with J and K inside the list", () => {
    expect(step(-1, 3, 1)).toBe(0);
    expect(step(-1, 3, -1)).toBe(2);
    expect(step(0, 3, -1)).toBe(0);
    expect(step(2, 3, 1)).toBe(2);
    expect(step(1, 3, 1)).toBe(2);
    expect(step(0, 0, 1)).toBe(-1);
  });

  it("finds the next item still waiting, wrapping round", () => {
    const keys = ["a", "b", "c", "d"];
    expect(nextWaiting(keys, new Set(["a", "b"]), 1)).toBe(2);
    expect(nextWaiting(keys, new Set(["c", "d"]), 2)).toBe(0);
    expect(nextWaiting(keys, new Set(keys), 0)).toBe(-1);
  });

  it("labels progress", () => {
    expect(progressLabel(3, 7)).toBe("3 of 7 cleared");
  });
});
