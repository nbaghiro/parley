import { describe, expect, it } from "vitest";

import type { CardRef } from "@/lib/api/conversation";

import {
    clockLabel,
    dailyLabel,
    dayLine,
    needsCardFor,
    noSummaryLine,
    promptCards,
    todayMode,
    zoneCity,
} from "./today";

const NOW = new Date("2026-11-28T15:30:00Z");

describe("todayMode", () => {
    it("is the prompt until the API says the recruiter has written today", () => {
        expect(todayMode(false)).toBe("prompt");
        expect(todayMode(true)).toBe("thread");
    });

    it("is the conversation while a message is on its way", () => {
        expect(todayMode(false, true)).toBe("thread");
    });
});

describe("promptCards", () => {
    it("puts the summary's needs card first and keeps its other cards", () => {
        const brief: { cards: CardRef[] } = {
            cards: [
                { type: "stats", ref: "user:u1" },
                { type: "needs", ref: "user:u1" },
            ],
        };
        expect(promptCards(brief, "u1")).toEqual([
            { type: "needs", ref: "user:u1" },
            { type: "stats", ref: "user:u1" },
        ]);
    });

    it("shows the recruiter's needs card when there's no summary", () => {
        expect(promptCards(null, "u9")).toEqual([needsCardFor("u9")]);
    });
});

describe("noSummaryLine", () => {
    const today = { brief_at: "11:00", tz: "America/Toronto", needs_total: 2 };

    it("says when the summary comes, on the recruiter's clock", () => {
        // 11:00 in Toronto is 16:00 UTC, half an hour after NOW.
        const line = noSummaryLine(
            { ...today, brief_due_at: "2026-11-28T16:00:00Z" },
            NOW,
            "America/Toronto",
        );
        expect(line).toBe(
            "Your summary of the day arrives at 11:00 AM. Until then, here's what's waiting.",
        );
    });

    it("names the recruiter's zone when the browser is elsewhere, and never shifts the time", () => {
        const line = noSummaryLine(
            { ...today, brief_due_at: "2026-11-28T16:00:00Z" },
            NOW,
            "Europe/Berlin",
        );
        expect(line).toBe(
            "Your summary of the day arrives at 11:00 AM Toronto time. Until then, here's what's waiting.",
        );
    });

    it("says there isn't one yet once the time has passed", () => {
        const line = noSummaryLine(
            { ...today, brief_due_at: "2026-11-28T15:00:00Z" },
            NOW,
            "America/Toronto",
        );
        expect(line).toBe("There's no summary yet today. Here's what's waiting.");
    });

    it("doesn't point at what's waiting when nothing is", () => {
        const empty = { ...today, needs_total: 0 };
        expect(
            noSummaryLine(
                { ...empty, brief_due_at: "2026-11-28T16:00:00Z" },
                NOW,
                "America/Toronto",
            ),
        ).toBe("Your summary of the day arrives at 11:00 AM.");
        expect(
            noSummaryLine(
                { ...empty, brief_due_at: "2026-11-28T15:00:00Z" },
                NOW,
                "America/Toronto",
            ),
        ).toBe("There's no summary yet today.");
    });
});

describe("labels", () => {
    it("names the daily time", () => {
        expect(dailyLabel("07:00")).toBe("Daily at 7:00 AM");
        expect(dailyLabel("18:30")).toBe("Daily at 6:30 PM");
        expect(dailyLabel("soon")).toBe("Daily summary");
        expect(clockLabel("23:59")).toBe("11:59 PM");
    });

    it("writes the recruiter's day from the API's date, whatever the browser's day", () => {
        expect(dayLine("2026-11-28")).toBe("Saturday, November 28");
        expect(dayLine("nonsense")).toBeNull();
    });

    it("names a zone by its city", () => {
        expect(zoneCity("America/St_Johns")).toBe("St Johns");
        expect(zoneCity("UTC")).toBe("UTC");
    });
});
