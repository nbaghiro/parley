import { describe, expect, it } from "vitest";

import type { Message } from "@/lib/api/conversation";

import { dayLabel, groupByDay, roleLabel, timeLabel } from "./days";
import { parseInline, parseProse } from "./markup";
import { applyEvent, arrivals, mergeLatest, prependPage, STREAM_FAILED, withoutOutgoing, type StreamingReply } from "./useConversation";

describe("parseProse", () => {
  it("splits paragraphs on blank lines and joins single breaks", () => {
    expect(parseProse("I read the description.\nIt's for payments.\n\nHere's the plan.")).toEqual([
      { kind: "p", spans: [{ text: "I read the description. It's for payments." }] },
      { kind: "p", spans: [{ text: "Here's the plan." }] },
    ]);
  });

  it("reads lists, headings, bold and italic, and nothing else", () => {
    expect(parseProse("## Good morning\n\n- one\n- **two**\n\n<b>not html</b>")).toEqual([
      { kind: "h", spans: [{ text: "Good morning" }] },
      { kind: "ul", items: [[{ text: "one" }], [{ text: "two", bold: true }]] },
      { kind: "p", spans: [{ text: "<b>not html</b>" }] },
    ]);
    expect(parseInline("a *b* c")).toEqual([{ text: "a " }, { text: "b", italic: true }, { text: " c" }]);
    expect(parseInline("3 * 4 = 12")).toEqual([{ text: "3 * 4 = 12" }]);
    expect(parseProse("\n\n  \n")).toEqual([]);
  });
});

describe("thread labels", () => {
  const now = new Date(2026, 10, 28, 10, 0);

  it("names days relative to today", () => {
    expect(dayLabel(new Date(2026, 10, 28, 7, 0), now)).toBe("Today");
    expect(dayLabel(new Date(2026, 10, 27, 23, 0), now)).toBe("Yesterday");
    expect(dayLabel(new Date(2026, 10, 12, 9, 0), now)).toBe("Thursday, November 12");
    expect(dayLabel(new Date(2025, 0, 2, 9, 0), now)).toBe("Thursday, January 2, 2025");
  });

  it("formats times and roles", () => {
    expect(timeLabel(new Date(2026, 10, 28, 9, 42))).toBe("9:42 AM");
    expect(timeLabel(new Date("nope"))).toBe("");
    expect(roleLabel("planner")).toBe("Planner");
    expect(roleLabel("writer")).toBe("Writer");
    expect(roleLabel("user")).toBe("");
  });

  it("groups messages under their day, oldest first", () => {
    const at = (d: number, h: number) => ({ created_at: new Date(2026, 10, d, h).toISOString() });
    const groups = groupByDay([at(12, 9), at(12, 10), at(28, 8)], now);
    expect(groups.map((g) => [g.label, g.items.length])).toEqual([
      ["Thursday, November 12", 2],
      ["Today", 1],
    ]);
  });
});

describe("the streaming reply", () => {
  const empty: StreamingReply = { speaker: "planner", text: "", cards: [], status: null, error: null, noticed: false };

  it("folds text, cards and status into the reply", () => {
    let reply = applyEvent(empty, { event: "message", id: "m1", speaker: "planner" });
    reply = applyEvent(reply, { event: "status", text: "Reading the description" });
    expect(reply.status).toBe("Reading the description");
    reply = applyEvent(reply, { event: "text", delta: "Here's " });
    reply = applyEvent(reply, { event: "text", delta: "the plan." });
    reply = applyEvent(reply, { event: "card", type: "plan", ref: "search:s1" });
    reply = applyEvent(reply, { event: "card", type: "plan", ref: "search:s1" });
    expect(reply).toMatchObject({ text: "Here's the plan.", status: null, cards: [{ type: "plan", ref: "search:s1" }] });
    expect(applyEvent(reply, { event: "done", id: "m1" }).error).toBeNull();
  });

  it("says what failed, leaving the explanation to a notice card when there is one", () => {
    expect(applyEvent(empty, { event: "error", text: "" }).error).toBe(STREAM_FAILED);
    expect(applyEvent(empty, { event: "error", text: "The model timed out." }).error).toBe(`${STREAM_FAILED} The model timed out.`);
    expect(applyEvent(empty, { event: "error", text: "Limit reached.", notice: "notice:log:n1" })).toMatchObject({
      error: "Limit reached.",
      noticed: true,
    });
  });

  it("puts an older page in front without repeating messages", () => {
    const m = (id: string) => ({ id }) as Message;
    expect(prependPage([m("a"), m("b")], [m("b"), m("c")]).map((x) => x.id)).toEqual(["a", "b", "c"]);
  });

  it("holds back a stored copy of the message still on its way, and anything after it", () => {
    const m = (id: string, speaker: string, body: string) => ({ id, speaker, body }) as Message;
    const stored = [m("1", "user", "Hi"), m("2", "planner", "Hello"), m("3", "user", "New req"), m("4", "planner", "Here's")];
    const outgoing = { body: "New req", files: [], at: "2026-11-28T10:00:00Z" };
    expect(withoutOutgoing(stored, outgoing).map((x) => x.id)).toEqual(["1", "2"]);
    // Not stored yet, or nothing on its way: the page is shown as it is.
    expect(withoutOutgoing(stored.slice(0, 2), outgoing).map((x) => x.id)).toEqual(["1", "2"]);
    expect(withoutOutgoing(stored, null)).toBe(stored);
  });

  it("folds a polled latest page in behind older pages and finds what arrived", () => {
    const m = (id: string, at: string) => ({ id, created_at: `2026-11-28T10:0${at}:00Z` }) as Message;
    const shown = [m("a", "0"), m("b", "1"), m("c", "2")];
    const page = [m("b", "1"), m("c", "2"), m("d", "3")];
    expect(mergeLatest(shown, page).map((x) => x.id)).toEqual(["a", "b", "c", "d"]);
    expect(arrivals(shown, page).map((x) => x.id)).toEqual(["d"]);
    expect(arrivals(shown, shown)).toEqual([]);
    expect(mergeLatest(shown, []).map((x) => x.id)).toEqual(["a", "b", "c"]);
  });
});
