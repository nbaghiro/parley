import { describe, expect, it } from "vitest";

import { connectionLine, keyProblem, toConnection, toConnections } from "./connections";

describe("connections", () => {
  it("reads connections from a list or an object, dropping unknown providers", () => {
    expect(toConnections([{ provider: "pdl", status: "ok", handle: "key ending 7f2a" }, { provider: "other" }, null])).toEqual([
      { provider: "pdl", status: "ok", handle: "key ending 7f2a" },
    ]);
    expect(toConnections({ connections: [{ provider: "apollo", status: "failed" }] })).toEqual([{ provider: "apollo", status: "failed", handle: null }]);
    expect(toConnections("nope")).toEqual([]);
    expect(toConnection({ provider: "gmail", status: "weird", handle: "" })).toEqual({ provider: "gmail", status: "ok", handle: null });
  });

  it("checks a pasted key before sending it", () => {
    expect(keyProblem("   ")).toBe("Paste the key first.");
    expect(keyProblem("abc def ghi jkl mno")).toBe("A key has no spaces. Check that only the key was copied.");
    expect(keyProblem("abc")).toMatch(/too short/);
    expect(keyProblem("x".repeat(300))).toMatch(/too long/);
    expect(keyProblem("  0123456789abcdef  ")).toBeNull();
  });

  it("says how each provider stands", () => {
    expect(connectionLine(undefined)).toEqual({ text: "Not connected", tone: "neutral" });
    expect(connectionLine({ provider: "pdl", status: "ok", handle: "key ending 7f2a" })).toEqual({ text: "Connected, key ending 7f2a", tone: "good" });
    expect(connectionLine({ provider: "pdl", status: "ok", handle: null }).text).toBe("Connected");
    expect(connectionLine({ provider: "apollo", status: "failed", handle: null }).tone).toBe("bad");
  });
});
