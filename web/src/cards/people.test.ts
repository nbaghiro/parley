import { describe, expect, it } from "vitest";

import {
    actedNote,
    canDecide,
    careerRange,
    fitLabel,
    originLabel,
    peopleEmpty,
    peopleTitle,
    personKey,
    resultLabel,
    roleLine,
    selectionNote,
    shownLabel,
    stageNote,
} from "./people";

describe("decisions", () => {
    it("follow the API's approve, skip and undo rules", () => {
        expect(canDecide("new", "approve")).toBe(true);
        expect(canDecide("approved", "approve")).toBe(false);
        expect(canDecide("approved", "undo")).toBe(true);
        expect(canDecide("contacted", "skip")).toBe(false);
        expect(actedNote("undo", 2)).toBe("Moved 2 people back to waiting.");
    });
});

describe("labels", () => {
    it("writes the people card's title, empty state, shown and selection lines", () => {
        expect(peopleTitle("proposed", 2)).toBe("2 proposed people");
        expect(peopleTitle("proposed", 1)).toBe("1 proposed person");
        expect(peopleTitle("approved", 3)).toBe("3 approved people");
        expect(peopleTitle("all", 4)).toBe("4 people");
        expect(peopleEmpty("proposed")).toMatch(/^No one is waiting for your approval\./);
        expect(shownLabel(4, 12)).toBe("top 4 shown");
        expect(shownLabel(4, 4)).toBe("");
        expect(selectionNote(2, 4, 12)).toBe("+8 more · 2 selected");
        expect(selectionNote(0, 2, 2)).toBe("0 selected");
        expect(selectionNote(3, 3, 3, 2)).toBe("3 selected · 2 can be approved");
        expect(actedNote("approve", 1)).toBe("Approved 1 person.");
        expect(actedNote("skip", 3)).toBe("Skipped 3 people.");
    });

    it("writes the line under a name", () => {
        expect(
            roleLine({
                title: "Staff Engineer",
                company: "Lumen Pay",
                years: 9,
                location: "Toronto",
            }),
        ).toBe("Staff Engineer at Lumen Pay · 9 yrs · Toronto");
        expect(roleLine({ title: "", company: "Lumen Pay", years: 1, location: "" })).toBe(
            "Lumen Pay · 1 yr",
        );
        expect(roleLine({ title: "", company: "", years: null, location: "" })).toBe("");
    });

    it("writes career ranges, origins and stage notes", () => {
        expect(careerRange({ from: "2021", to: null })).toBe("2021 to now");
        expect(careerRange({ from: "2016", to: "2019" })).toBe("2016 to 2019");
        expect(careerRange({ from: "2019", to: "2019" })).toBe("2019");
        expect(careerRange({ from: "", to: "2019" })).toBe("Until 2019");
        expect(careerRange({ from: "", to: null })).toBe("");
        const now = new Date("2026-11-28T00:00:00Z");
        expect(originLabel({ kind: "export", fetched_at: "2026-11-10T12:00:00Z" }, now)).toBe(
            "LinkedIn CSV export, Nov 10",
        );
        expect(originLabel({ kind: "pdl", fetched_at: "2025-03-02T12:00:00Z" }, now)).toBe(
            "People Data Labs, Mar 2, 2025",
        );
        const quiet = { proposed: false, can_resolve: false, handoff_why: null };
        expect(stageNote({ ...quiet, stage: "new", proposed: true })).toEqual({
            text: "Waiting for your approval",
            need: true,
        });
        expect(stageNote({ ...quiet, stage: "new" })).toEqual({
            text: "Below the fit line",
            need: false,
        });
        expect(stageNote({ ...quiet, stage: "handed_off", can_resolve: true })).toEqual({
            text: "Handed to you",
            need: true,
        });
        // Marked done: still the recruiter's, but no longer waiting.
        expect(stageNote({ ...quiet, stage: "handed_off" })).toEqual({
            text: "Handed off",
            need: false,
        });
        // An open hand-off waits on the recruiter whatever the stage.
        expect(stageNote({ ...quiet, stage: "contacted", handoff_why: "Asked about pay" })).toEqual(
            { text: "Handed to you", need: true },
        );
        expect(stageNote({ ...quiet, stage: "approved" })).toEqual({
            text: "Approved",
            need: false,
        });
    });
});

describe("small labels", () => {
    it("names the fit, an unscored verdict and the person card's key", () => {
        expect(fitLabel(null)).toBe("not scored yet");
        expect(fitLabel(80)).toBe("fit 80");
        expect(resultLabel(null)).toBe("not scored");
        expect(resultLabel("met")).toBe("met");
        expect(personKey("c1")).toBe("person:candidate:c1");
    });
});
