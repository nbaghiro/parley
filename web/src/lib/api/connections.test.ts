import { describe, expect, it } from "vitest";

import { toConnections } from "./connections";

describe("toConnections", () => {
  it("keeps known providers from a bare list or a wrapped one", () => {
    expect(toConnections([{ provider: "gmail", status: "ok", handle: "avery@example.com" }, { provider: "pdl" }, null])).toEqual([
      { provider: "gmail", status: "ok", handle: "avery@example.com" },
    ]);
    expect(toConnections({ connections: [{ provider: "gmail", status: "failed" }] })).toEqual([{ provider: "gmail", status: "failed", handle: null }]);
    expect(toConnections("nope")).toEqual([]);
  });
});
