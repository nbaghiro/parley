import { describe, expect, it } from "vitest";

import { pagesLabel } from "@/lib/format";
import { fixturePlan } from "@/test/cards";

import {
    cleanSection,
    linesToList,
    overrides,
    ownerLabel,
    partOwner,
    planSubtitle,
    rubricShares,
    rubricTotal,
    sectionProblem,
    weightWidth,
} from "./plan";
import { changeLines, proposalOutcome } from "./proposal";

describe("the plan card's data", () => {
    it("says what the plan is for", () => {
        const plan = fixturePlan("s1");
        expect(planSubtitle(plan)).toBe("Northwind · Toronto or remote in Canada · Draft");
    });

    it("tells the search's own rules from the recruiter's defaults", () => {
        const base = fixturePlan("s1");
        const plan = fixturePlan("s1", {
            status: "running",
            rules: { ...base.rules, autonomy: "autopilot" },
            effective: { ...base.effective, autonomy: "autopilot", target: 20 },
        });
        expect(overrides(plan, "autonomy")).toBe(true);
        expect(overrides(plan, "target")).toBe(false);
        expect(partOwner(plan, "autonomy")).toEqual({ label: "This search", mine: true });
        expect(partOwner(plan, "target")).toEqual({ label: "Your default", mine: true });
    });

    it("says who set a section", () => {
        const now = new Date("2026-11-28T12:00:00Z");
        expect(ownerLabel("you", "2026-11-27T15:00:00Z", now)).toBe("You, Nov 27");
        expect(ownerLabel("parley", null, now)).toBe("Parley");
        expect(ownerLabel("parley", "2025-03-02T15:00:00Z", now)).toBe("Parley, Mar 2, 2025");
        expect(ownerLabel(null, "2026-11-27T15:00:00Z", now)).toBe("");
    });
});

describe("section editing", () => {
    it("turns typed lines into a clean list", () => {
        expect(linesToList("Go\n\n- Java \ngo\n• Kotlin")).toEqual(["Go", "Java", "Kotlin"]);
    });

    it("refuses sections that can't be saved, in the recruiter's terms", () => {
        expect(
            sectionProblem({
                key: "role",
                value: { title: " ", company: "", location: "", level: "", salary: "" },
            }),
        ).toBe("Give the role a title.");
        expect(sectionProblem({ key: "objective", value: "  " })).toBe(
            "Write the objective in a sentence or two.",
        );
        expect(sectionProblem({ key: "objective", value: "x".repeat(2001) })).toBe(
            "Keep the objective under 2,000 characters.",
        );
        expect(
            sectionProblem({
                key: "criteria",
                value: {
                    must: [],
                    nice: [],
                    titles: [],
                    companies: ["Acme"],
                    locations: [],
                    exclude: [],
                },
            }),
        ).toBe("Add at least one must-have, nice-to-have or title.");
        expect(sectionProblem({ key: "rubric", value: [] })).toBe(
            "Add at least one line to score against.",
        );
        expect(
            sectionProblem({ key: "rubric", value: [{ line: "", detail: "", weight: 10 }] }),
        ).toBe("Every rubric line needs a name.");
        expect(
            sectionProblem({ key: "rubric", value: [{ line: "Go", detail: "", weight: 101 }] }),
        ).toBe("Weights are whole numbers from 0 to 100.");
        expect(
            sectionProblem({
                key: "rubric",
                value: [{ line: "Go", detail: "", weight: Number.NaN }],
            }),
        ).toBe("Weights are whole numbers from 0 to 100.");
        expect(
            sectionProblem({ key: "rubric", value: [{ line: "Go", detail: "", weight: 0 }] }),
        ).toBe("At least one line needs a weight above 0.");
        expect(sectionProblem({ key: "line", value: 85.5 })).toBe(
            "The fit line is a whole number from 0 to 100.",
        );
        expect(sectionProblem({ key: "line", value: 85 })).toBeNull();
        expect(sectionProblem({ key: "sequence", value: [] })).toBe("Add at least one step.");
        expect(
            sectionProblem({
                key: "sequence",
                value: [{ day: 61, channel: "email", label: "", inmail: false }],
            }),
        ).toBe("Days are whole numbers from 0 to 60.");
        expect(sectionProblem({ key: "handoff", value: [] })).toBeNull();
        expect(sectionProblem({ key: "target", value: 0 })).toBe(
            "Use a whole number from 1 to 200.",
        );
        expect(sectionProblem({ key: "credits", value: 100_001 })).toBe(
            "Use a whole number from 0 to 100,000.",
        );
        expect(sectionProblem({ key: "credits", value: 0 })).toBeNull();
        expect(sectionProblem({ key: "guidance", value: ["x".repeat(501)] })).toBe(
            "Keep each instruction under 500 characters.",
        );
    });

    it("trims what it sends and puts steps in day order", () => {
        expect(cleanSection({ key: "objective", value: "  Hire one.  " })).toBe("Hire one.");
        expect(
            cleanSection({
                key: "role",
                value: { title: " Lead ", company: "Acme ", location: "", level: "", salary: "" },
            }),
        ).toMatchObject({ title: "Lead", company: "Acme" });
        expect(
            cleanSection({
                key: "sequence",
                value: [
                    { day: 7, channel: "linkedin", label: " Note ", inmail: false },
                    { day: 0, channel: "email", label: "Intro", inmail: false },
                ],
            }),
        ).toEqual([
            { day: 0, channel: "email", label: "Intro", inmail: false },
            { day: 7, channel: "linkedin", label: "Note", inmail: false },
        ]);
        expect(
            cleanSection({ key: "rubric", value: [{ line: " Go ", detail: " ", weight: 5 }] }),
        ).toEqual([{ line: "Go", detail: "", weight: 5 }]);
    });

    it("summarises the rubric", () => {
        const lines = [{ weight: 35 }, { weight: 25 }, { weight: 0 }];
        expect(rubricTotal(lines)).toBe(60);
        expect(weightWidth(35, lines)).toBe(100);
        expect(weightWidth(25, lines)).toBe(71);
        expect(weightWidth(5, [{ weight: 0 }])).toBe(0);
    });

    it("shows each rubric line as its share of the total, adding up to 100", () => {
        expect(rubricShares([40, 20, 20, 20, 20].map((weight) => ({ weight })))).toEqual([
            33, 17, 17, 17, 16,
        ]);
        expect(rubricShares([{ weight: 1 }, { weight: 1 }, { weight: 1 }])).toEqual([34, 33, 33]);
        expect(rubricShares([{ weight: 0 }])).toEqual([0]);
    });
});

describe("proposal and file cards", () => {
    it("words what a suggestion would change", () => {
        expect(
            changeLines({
                rubric: [
                    { line: "Payments", weight: 40 },
                    { line: "Go", weight: 20 },
                ],
                line: 75,
                autonomy: "autopilot",
            }),
        ).toEqual(["Rubric: Payments 40%, Go 20%", "Fit line: 75", "Autonomy: Autopilot"]);
        expect(changeLines({})).toEqual([]);
        expect(proposalOutcome({ status: "resolved", accepted: true })).toBe("Accepted.");
        expect(proposalOutcome({ status: "resolved", accepted: false })).toBe("Dismissed.");
        expect(proposalOutcome({ status: "withdrawn", accepted: null })).toBe(
            "Parley withdrew this suggestion.",
        );
    });

    it("counts a file's pages", () => {
        expect(pagesLabel(1)).toBe("1 page");
        expect(pagesLabel(3)).toBe("3 pages");
        expect(pagesLabel(null)).toBe("");
    });
});
