import { describe, expect, it } from "vitest";

import { asNeedsCard, itemsLabel, lineLabel, needsHref, toNeedsData, type NeedsCardData } from "./needs";

function needs(groups: NeedsCardData["groups"], total = groups.reduce((s, g) => s + g.count, 0)): NeedsCardData {
  return { type: "needs", key: "needs:user:u1", ref: "user:u1", search_id: null, search_title: null, total, groups };
}

describe("toNeedsData", () => {
  it("shows the groups with something in them, most urgent first, with labels that agree with the counts", () => {
    const data = toNeedsData(
      needs([
        { key: "replies", label: "Replies", count: 1, line: "Fatima Haddad: asked about on-call", first: "reply:message:m1" },
        { key: "people", label: "People to review", count: 3, line: "Priya, Marcus and Elena", first: "person:candidate:c1" },
        { key: "drafts", label: "Messages to approve", count: 1, line: "For Priya", first: "draft:message:m2" },
        { key: "handoffs", label: "Handed to you", count: 0, line: "", first: null },
        { key: "proposals", label: "Suggestions", count: 0, line: "", first: null },
        { key: "connections", label: "Connections", count: 1, line: "Gmail needs reconnecting", first: "connection:connection:gmail" },
      ]),
    );
    expect(data.total).toBe(6);
    expect(data.lines.map((l) => [l.key, l.count, l.label, l.tab])).toEqual([
      ["replies", 1, "reply to answer", "replies"],
      ["drafts", 1, "message to approve", "drafts"],
      ["people", 3, "people to review", "people"],
      ["connections", 1, "connection to fix", "connections"],
    ]);
    expect(data.lines[2]!.detail).toBe("Priya, Marcus and Elena");
  });
});

describe("asNeedsCard", () => {
  it("takes the API's shape and refuses anything else", () => {
    const good = needs([{ key: "people", label: "People to review", count: 2, line: "Priya and Marcus", first: "person:candidate:c1" }]);
    expect(asNeedsCard(good)).toBe(good);
    // The shape the card used to guess at: `lines` and `checks` aren't the API's.
    expect(asNeedsCard({ total: 1, lines: [{ key: "checks", count: 1, line: "Gmail" }] })).toBeNull();
    expect(asNeedsCard({ total: 1, groups: [{ key: "checks", count: 1, line: "Gmail" }] })).toBeNull();
    expect(asNeedsCard(null)).toBeNull();
  });
});

describe("labels and links", () => {
  it("agrees with the count", () => {
    expect(lineLabel("handoffs", 1)).toBe("person handed to you");
    expect(lineLabel("proposals", 2)).toBe("suggestions");
    expect(itemsLabel(0)).toBe("Nothing waiting");
    expect(itemsLabel(1)).toBe("1 item");
    expect(itemsLabel(4)).toBe("4 items");
  });

  it("opens Needs you on the line's tab", () => {
    expect(needsHref("people")).toBe("/needs?tab=people");
    expect(needsHref("all")).toBe("/needs");
  });
});
