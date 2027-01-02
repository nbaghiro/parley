import { describe, expect, it } from "vitest";

import type { TimelineItem } from "@/lib/api/people";
import { must } from "@/test/helpers";

import {
    historyLine,
    historyWho,
    latestReply,
    shortDate,
    heldByPause,
    statusLine,
    waitingDrafts,
} from "./outreach";

function item(over: Partial<TimelineItem["message"]>): TimelineItem {
    return {
        search_title: "Payments",
        message: {
            id: "m",
            candidate_id: "c1",
            search_id: "s1",
            channel: "email",
            direction: "out",
            author: "parley",
            key: null,
            status: "sent",
            intent: null,
            subject: null,
            body: "",
            due_at: null,
            sent_at: null,
            created_at: "2026-11-20T10:00:00Z",
            ...over,
        },
    };
}

const ITEMS = [
    item({ id: "sent", status: "sent", sent_at: "2026-11-18T10:00:00Z", subject: "Intro" }),
    item({ id: "reply", direction: "in", author: null, status: "received", body: "Sounds good" }),
    item({ id: "draft", status: "draft" }),
    item({ id: "approved", status: "approved", due_at: "2026-11-21T14:00:00Z" }),
    item({ id: "failed", status: "failed" }),
    item({ id: "cancelled", status: "cancelled" }),
];

describe("the timeline", () => {
    it("finds what's still to send and the latest reply", () => {
        expect(waitingDrafts(ITEMS).map((i) => i.message.id)).toEqual([
            "draft",
            "approved",
            "failed",
        ]);
        expect(latestReply(ITEMS)?.message.id).toBe("reply");
        expect(latestReply(ITEMS.slice(0, 1))).toBeNull();
    });

    it("says where each message stands", () => {
        const now = new Date(2026, 10, 20, 9, 0);
        expect(statusLine(must(ITEMS[0]).message, now)).toBe("Sent Nov 18");
        expect(statusLine(must(ITEMS[1]).message, now)).toBe("Replied Nov 20");
        expect(statusLine(must(ITEMS[2]).message, now)).toBe("Draft, waiting for you");
        expect(statusLine(must(ITEMS[3]).message, now)).toMatch(/^Sends tomorrow /);
        expect(statusLine(must(ITEMS[4]).message, now)).toBe("Didn't send");
        expect(statusLine(must(ITEMS[5]).message, now)).toBe("Cancelled");
    });

    it("says an approved email whose time has come is sending soon, not a time already past", () => {
        const now = new Date(2026, 10, 20, 9, 0);
        const approved = must(ITEMS[3]).message;
        const due = new Date(2026, 10, 20, 8, 58).toISOString();
        expect(statusLine({ ...approved, due_at: due }, now)).toBe("Approved, sending soon");
    });

    it("says an approved email a pause holds is paused, not when it sends", () => {
        const now = new Date(2026, 10, 20, 9, 0);
        const approved = must(ITEMS[3]).message;
        const held = (over: { paused?: boolean; search_status?: "running" | "paused" }) =>
            heldByPause(
                approved,
                [{ candidate_id: "c1", paused: false, search_status: "running", ...over }],
                false,
            );
        expect(held({})).toBe(false);
        expect(held({ paused: true })).toBe(true);
        expect(held({ search_status: "paused" })).toBe(true);
        expect(heldByPause(approved, [], true)).toBe(true);
        expect(heldByPause(must(ITEMS[0]).message, [], true)).toBe(false);
        expect(statusLine(approved, now, true)).toBe("Approved, paused");
    });
});

describe("rows", () => {
    it("reads the subject or the start of the body", () => {
        expect(historyLine({ subject: "Intro", body: "x" })).toBe("Intro");
        expect(historyLine({ subject: null, body: "Hi\n\nthere" })).toBe("Hi there");
        expect(historyLine({ subject: "", body: "x".repeat(100) }, 10)).toBe("xxxxxxxxx…");
    });

    it("names who wrote it and when", () => {
        expect(historyWho({ direction: "in", author: null }, "Maya")).toBe("Maya");
        expect(historyWho({ direction: "out", author: "parley" }, "Maya")).toBe("Parley");
        expect(historyWho({ direction: "out", author: "you" }, "Maya")).toBe("You");
        expect(shortDate("2026-11-18T10:00:00Z", new Date(2026, 10, 28))).toBe("Nov 18");
        expect(shortDate("2025-11-18T10:00:00Z", new Date(2026, 10, 28))).toBe("Nov 18, 2025");
        expect(shortDate(null)).toBe("");
    });
});
