import { afterEach, describe, expect, it } from "vitest";

import { fakeApi } from "@/test/fakeApi";

import { getDecisions, toDecision, type LogEntry } from "./decisions";

function entry(id: string, text: string | null, who = "You", why: string | null = null): LogEntry {
  return { id, run_id: null, actor: "user", verb: "stage.changed", subject: "candidate:c1", data: {}, created_at: "2026-11-27T15:00:00Z", who, text, why };
}

let restore: (() => void) | undefined;
afterEach(() => restore?.());

describe("toDecision", () => {
  it("takes the API's words, who made it and why", () => {
    expect(toDecision(entry("l1", "Skipped Maya Okafor", "You", "Below the bar"))).toEqual({
      id: "l1",
      at: "2026-11-27T15:00:00Z",
      who: "You",
      what: "Skipped Maya Okafor",
      why: "Below the bar",
    });
  });

  it("leaves out an entry the API has no words for", () => {
    expect(toDecision(entry("l2", null))).toBeNull();
    expect(toDecision(entry("l3", "  "))).toBeNull();
  });
});

describe("getDecisions", () => {
  it("asks the API for decisions only, a page at a time, and passes the cursor", async () => {
    const urls: URL[] = [];
    const api = fakeApi({
      "GET /api/log": (_b, url) => {
        urls.push(url);
        return { body: { entries: [entry("l1", "Approved Priya Raman", "Writer"), entry("l2", null)], before: "l1" } };
      },
    });
    restore = api.restore;
    const page = await getDecisions("l9", 8);
    expect(page.before).toBe("l1");
    expect(page.decisions.map((d) => `${d.who}: ${d.what}`)).toEqual(["Writer: Approved Priya Raman"]);
    expect(urls[0]?.searchParams.get("decisions")).toBe("true");
    expect(urls[0]?.searchParams.get("before")).toBe("l9");
    expect(urls[0]?.searchParams.get("limit")).toBe("8");
  });
});
