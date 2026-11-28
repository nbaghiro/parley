import { describe, expect, it } from "vitest";

import { blockProblem, canRemove, normaliseBlock, toBlocks } from "./blocks";

describe("toBlocks", () => {
  it("reads rows newest first and skips broken ones", () => {
    const rows = toBlocks([
      { id: "b1", value: "old@example.com", reason: "opt_out", created_at: "2026-11-01T00:00:00Z" },
      { id: "b2", value: "new@example.com", reason: "manual", created_at: "2026-11-20T00:00:00Z" },
      { id: "b3", value: "", reason: "manual" },
      { value: "noid@example.com" },
      { id: "b4", value: "odd@example.com", reason: "unknown", created_at: null },
    ]);
    expect(rows.map((b) => b.id)).toEqual(["b2", "b1", "b4"]);
    expect(rows[2]!.reason).toBe("manual");
    expect(toBlocks({ blocks: [{ id: "b1", value: "a@b.co", reason: "bounce" }] })).toHaveLength(1);
    expect(toBlocks("nope")).toEqual([]);
  });
});

describe("normaliseBlock and blockProblem", () => {
  it("takes an email or a LinkedIn profile URL", () => {
    expect(normaliseBlock("  Maya@Example.COM ")).toBe("maya@example.com");
    expect(normaliseBlock("linkedin.com/in/maya-okafor/")).toBe("https://www.linkedin.com/in/maya-okafor");
    expect(normaliseBlock("https://ca.linkedin.com/in/maya?trk=x")).toBe("https://www.linkedin.com/in/maya");
    expect(normaliseBlock("https://linkedin.com/company/northwind")).toBeNull();
    expect(normaliseBlock("not an address")).toBeNull();
  });

  it("says what to fix before sending", () => {
    expect(blockProblem("")).toBe("Enter an email address or a LinkedIn profile URL.");
    expect(blockProblem("maya")).toMatch(/^That isn't an email address/);
    expect(blockProblem("MAYA@example.com", [{ id: "b1", value: "maya@example.com", reason: "manual", createdAt: null }])).toBe("That's already on the list.");
    expect(blockProblem("maya@example.com")).toBeNull();
  });

  it("keeps unsubscribes, bounces and complaints on the list", () => {
    expect(canRemove({ reason: "manual" })).toBe(true);
    expect(canRemove({ reason: "opt_out" })).toBe(false);
    expect(canRemove({ reason: "bounce" })).toBe(false);
    expect(canRemove({ reason: "complaint" })).toBe(false);
  });
});
