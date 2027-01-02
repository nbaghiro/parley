import { describe, expect, it } from "vitest";

import type { CardRef, Turn } from "@/lib/api/conversation";

import { dayLabel, groupByDay, timeLabel } from "./days";
import { parseInline, parseProse } from "./markup";
import {
    applyEvent,
    changes,
    mergeLatest,
    prependPage,
    STREAM_FAILED,
    withoutOutgoing,
    type StreamingReply,
} from "./useConversation";

function turn(overrides: Partial<Turn> & Pick<Turn, "id">): Turn {
    return {
        search_id: null,
        speaker: "parley",
        kind: "message",
        attachments: [],
        body: "",
        cards: [],
        created_at: "2026-11-28T10:00:00Z",
        ...overrides,
    };
}

describe("parseProse", () => {
    it("splits paragraphs on blank lines and joins single breaks", () => {
        expect(
            parseProse("I read the description.\nIt's for payments.\n\nHere's the plan."),
        ).toEqual([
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
        expect(parseInline("a *b* c")).toEqual([
            { text: "a " },
            { text: "b", italic: true },
            { text: " c" },
        ]);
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

    it("formats times", () => {
        expect(timeLabel(new Date(2026, 10, 28, 9, 42))).toBe("9:42 AM");
        expect(timeLabel(new Date("nope"))).toBe("");
    });

    it("groups messages under their day, oldest first", () => {
        const at = (d: number, h: number) => ({
            created_at: new Date(2026, 10, d, h).toISOString(),
        });
        const groups = groupByDay([at(12, 9), at(12, 10), at(28, 8)], now);
        expect(groups.map((g) => [g.label, g.items.length])).toEqual([
            ["Thursday, November 12", 2],
            ["Today", 1],
        ]);
    });
});

describe("the streaming reply", () => {
    const empty: StreamingReply = {
        id: null,
        speaker: "parley",
        text: "",
        cards: [],
        status: null,
        error: null,
    };

    it("folds text, cards and status into the reply", () => {
        let reply = applyEvent(empty, { event: "message", id: "m1", speaker: "parley" });
        expect(reply.id).toBe("m1");
        reply = applyEvent(reply, { event: "status", text: "Reading the description" });
        expect(reply.status).toBe("Reading the description");
        reply = applyEvent(reply, { event: "text", delta: "Here's " });
        reply = applyEvent(reply, { event: "text", delta: "the plan." });
        reply = applyEvent(reply, { event: "card", type: "plan", ref: "search:s1" });
        reply = applyEvent(reply, { event: "card", type: "plan", ref: "search:s1" });
        expect(reply).toMatchObject({
            text: "Here's the plan.",
            status: null,
            cards: [{ type: "plan", ref: "search:s1" }],
        });
        expect(applyEvent(reply, { event: "done", id: "m1" }).error).toBeNull();
    });

    it("says what failed once, in the API's words when it sent some", () => {
        expect(applyEvent(empty, { event: "error", text: "" }).error).toBe(STREAM_FAILED);
        const daily = "Parley has used today's allowance, so it will pick up again tomorrow.";
        expect(applyEvent(empty, { event: "error", text: daily }).error).toBe(daily);
    });

    it("puts an older page in front without repeating messages", () => {
        const m = (id: string) => turn({ id });
        expect(prependPage([m("a"), m("b")], [m("b"), m("c")]).map((x) => x.id)).toEqual([
            "a",
            "b",
            "c",
        ]);
    });

    it("holds back a stored copy of the message still on its way, and anything after it", () => {
        const m = (id: string, speaker: Turn["speaker"], body: string) =>
            turn({ id, speaker, body });
        const stored = [
            m("1", "you", "Hi"),
            m("2", "parley", "Hello"),
            m("3", "you", "New req"),
            m("4", "parley", "Here's"),
        ];
        const outgoing = { body: "New req", files: [], at: "2026-11-28T10:00:00Z" };
        expect(withoutOutgoing(stored, outgoing).map((x) => x.id)).toEqual(["1", "2"]);
        // Not stored yet, or nothing on its way: the page is shown as it is.
        expect(withoutOutgoing(stored.slice(0, 2), outgoing).map((x) => x.id)).toEqual(["1", "2"]);
        expect(withoutOutgoing(stored, null)).toBe(stored);
    });

    it("folds a polled latest page in behind older pages and finds what arrived or changed", () => {
        const plan: CardRef = { type: "plan", ref: "search:s1" };
        const m = (id: string, at: string) => turn({ id, created_at: `2026-11-28T10:0${at}:00Z` });
        const shown = [m("a", "0"), m("b", "1"), m("c", "2")];
        const page = [m("b", "1"), m("c", "2"), m("d", "3")];
        expect(mergeLatest(shown, page).map((x) => x.id)).toEqual(["a", "b", "c", "d"]);
        expect(changes(shown, page).map((x) => x.id)).toEqual(["d"]);
        expect(changes(shown, shown)).toEqual([]);
        const written = [m("a", "0"), { ...m("b", "1"), body: "Done." }, m("c", "2")];
        expect(changes(shown, written).map((x) => x.id)).toEqual(["b"]);
        const carded = [m("a", "0"), m("b", "1"), { ...m("c", "2"), cards: [plan] }];
        expect(changes(shown, carded).map((x) => x.id)).toEqual(["c"]);
        expect(mergeLatest(shown, []).map((x) => x.id)).toEqual(["a", "b", "c"]);
    });
});
