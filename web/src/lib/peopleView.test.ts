import { describe, expect, it } from "vitest";

import { filterTabs, parseFilter, roleOf, rowStatus } from "./peopleView";

describe("the people view", () => {
    it("reads the stage from the URL", () => {
        expect(parseFilter("contacted")).toBe("contacted");
        expect(parseFilter("live")).toBe("all");
        expect(parseFilter(null)).toBe("all");
    });

    it("offers Everyone and each stage with someone in it, plus the one asked for", () => {
        expect(filterTabs({ new: 2, contacted: 0, replied: 1 }, "all")).toEqual([
            "all",
            "new",
            "replied",
        ]);
        expect(filterTabs({ new: 2 }, "declined")).toEqual(["all", "new", "declined"]);
    });

    it("says what happens next, or why nothing does", () => {
        const row = {
            do_not_contact: null,
            paused: false,
            next_step_line: "Follow-up sends Thu 9:00",
            search_status: "running" as const,
        };
        expect(rowStatus(row)).toBe("Follow-up sends Thu 9:00");
        expect(rowStatus({ ...row, paused: true })).toBe("Paused. Follow-up sends Thu 9:00");
        // The workflow's own "Paused" step isn't said twice for a person pause.
        expect(rowStatus({ ...row, paused: true, next_step_line: "Paused" })).toBe("Paused");
        expect(rowStatus({ ...row, next_step_line: "Paused" })).toBe("Paused");
        expect(rowStatus({ ...row, do_not_contact: "opted_out" })).toBe("Never contact");
        expect(rowStatus({ ...row, search_status: "closed" })).toBe("Search closed");
        expect(roleOf({ title: "Staff Engineer", company: "Lumen Pay" })).toBe(
            "Staff Engineer at Lumen Pay",
        );
        expect(roleOf({ title: "", company: "Lumen Pay" })).toBe("Lumen Pay");
    });
});
