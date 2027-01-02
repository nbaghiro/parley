import { describe, expect, it } from "vitest";

import { dayLabel, whenLabel } from "./days";

const NOW = new Date(2026, 10, 28, 10, 0); // Sat Nov 28, 10:00 local

function at(month: number, day: number, h: number, m = 0, year = 2026): string {
    return new Date(year, month, day, h, m).toISOString();
}

describe("whenLabel", () => {
    it("words a time as the API's next-step lines do", () => {
        expect(whenLabel(at(10, 28, 14, 30), NOW)).toBe("today 2:30 PM");
        expect(whenLabel(at(10, 29, 8, 30), NOW)).toBe("tomorrow 8:30 AM");
        expect(whenLabel(at(11, 2, 9), NOW)).toBe("Wed 9:00 AM");
        expect(whenLabel(at(11, 5, 9), NOW)).toBe("Dec 5 9:00 AM");
        expect(whenLabel(at(0, 4, 9, 0, 2027), NOW)).toBe("Jan 4 9:00 AM");
    });

    it("words a past time without a weekday that could read as next week", () => {
        expect(whenLabel(at(10, 28, 9, 5), NOW)).toBe("today 9:05 AM");
        expect(whenLabel(at(10, 27, 9, 5), NOW)).toBe("yesterday 9:05 AM");
        expect(whenLabel(at(10, 24, 9, 5), NOW)).toBe("Nov 24 9:05 AM");
        expect(whenLabel(at(11, 30, 9, 0, 2025), NOW)).toBe("Dec 30, 2025 9:00 AM");
    });

    it("gives nothing for a missing or broken time", () => {
        expect(whenLabel(null, NOW)).toBe("");
        expect(whenLabel("not a date", NOW)).toBe("");
    });
});

describe("dayLabel", () => {
    it("names today and yesterday, and the date before that", () => {
        expect(dayLabel(new Date(2026, 10, 28, 23), NOW)).toBe("Today");
        expect(dayLabel(new Date(2026, 10, 27, 1), NOW)).toBe("Yesterday");
        expect(dayLabel(new Date(2026, 10, 26), NOW)).toBe("Thursday, November 26");
        expect(dayLabel(new Date(2025, 10, 26), NOW)).toBe("Wednesday, November 26, 2025");
    });
});
