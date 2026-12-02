import { describe, expect, it } from "vitest";

import { PLAN_BRIEF } from "./fixtures";
import {
  cleanSection,
  linesToList,
  overrides,
  ownerLabel,
  partOwner,
  planSubtitle,
  rubricTotal,
  sectionProblem,
  toBrief,
  toPlanData,
  weightWidth,
} from "./plan";
import { changeLines, proposalOutcome } from "./proposal";
import { pagesLabel, toFileData, unknownCardHref } from "./shapes";

describe("the plan card's data", () => {
  it("reads the API's plan card", () => {
    const plan = toPlanData(
      { search_id: "s1", title: "Payments", status: "draft", brief: PLAN_BRIEF, missing: [], can_start: true },
      "search:s1",
    );
    expect(plan).toMatchObject({ id: "s1", title: "Payments", status: "draft", canStart: true, missing: [] });
    expect(plan.brief.line.value).toBe(80);
    expect(planSubtitle(plan)).toBe("Northwind · Toronto or remote in Canada · Draft");
    expect(plan.brief.guidance.value).toEqual(["Never mention the salary range."]);
  });

  it("reads the search's own rules over the recruiter's defaults", () => {
    const plan = toPlanData(
      { search_id: "s1", status: "running", brief: PLAN_BRIEF, rules: { autonomy: "autopilot", target: null }, effective: { autonomy: "autopilot", target: 20 } },
      "search:s1",
    );
    expect(plan.effective.autonomy).toBe("autopilot");
    expect(overrides(plan, "autonomy")).toBe(true);
    expect(overrides(plan, "target")).toBe(false);
    expect(partOwner(plan, "autonomy")).toEqual({ label: "This search", mine: true });
    expect(partOwner(plan, "target")).toEqual({ label: "Your default", mine: true });
    // Rules the API didn't send fall back to the defaults, so the card always renders.
    expect(plan.effective.sequence.length).toBeGreaterThan(0);
  });

  it("fills in every missing section, so an empty brief still renders", () => {
    const brief = toBrief({});
    expect(brief.role.value).toEqual({ title: "", company: "", location: "", level: "", salary: "" });
    expect(brief.criteria.value.must).toEqual([]);
    expect(brief.line.value).toBe(80);
    expect(brief.rubric).toEqual({ value: [], by: null, at: null });
    const plan = toPlanData({ status: "weird" }, "search:s9");
    expect(plan).toMatchObject({ id: "s9", title: "New search", status: "draft", canStart: true });
    expect(toPlanData({ status: "draft", missing: ["Add the job title."] }, "search:s9").canStart).toBe(false);
    expect(toPlanData({ status: "running" }, "search:s9").canStart).toBe(false);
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
    expect(sectionProblem("role", { title: " ", company: "", location: "", level: "", salary: "" })).toBe("Give the role a title.");
    expect(sectionProblem("objective", "  ")).toBe("Write the objective in a sentence or two.");
    expect(sectionProblem("objective", "x".repeat(2001))).toBe("Keep the objective under 2,000 characters.");
    expect(sectionProblem("criteria", { must: [], nice: [], titles: [], companies: ["Acme"], locations: [], exclude: [] })).toBe(
      "Add at least one must-have, nice-to-have or title.",
    );
    expect(sectionProblem("rubric", [])).toBe("Add at least one line to score against.");
    expect(sectionProblem("rubric", [{ line: "", detail: "", weight: 10 }])).toBe("Every rubric line needs a name.");
    expect(sectionProblem("rubric", [{ line: "Go", detail: "", weight: 101 }])).toBe("Weights are whole numbers from 0 to 100.");
    expect(sectionProblem("rubric", [{ line: "Go", detail: "", weight: Number.NaN }])).toBe("Weights are whole numbers from 0 to 100.");
    expect(sectionProblem("rubric", [{ line: "Go", detail: "", weight: 0 }])).toBe("At least one line needs a weight above 0.");
    expect(sectionProblem("line", 85.5)).toBe("The fit line is a whole number from 0 to 100.");
    expect(sectionProblem("line", 85)).toBeNull();
    expect(sectionProblem("sequence", [])).toBe("Add at least one step.");
    expect(sectionProblem("sequence", [{ day: 61, channel: "email", label: "" }])).toBe("Days are whole numbers from 0 to 60.");
    expect(sectionProblem("handoff", [])).toBeNull();
    expect(sectionProblem("target", 0)).toBe("Use a whole number from 1 to 200.");
    expect(sectionProblem("guidance", ["x".repeat(501)])).toBe("Keep each instruction under 500 characters.");
  });

  it("trims what it sends and puts steps in day order", () => {
    expect(cleanSection("objective", "  Hire one.  ")).toBe("Hire one.");
    expect(cleanSection("role", { title: " Lead ", company: "Acme ", location: "", level: "", salary: "" })).toMatchObject({ title: "Lead", company: "Acme" });
    expect(
      cleanSection("sequence", [
        { day: 7, channel: "linkedin", label: " Note " },
        { day: 0, channel: "email", label: "Intro" },
      ]),
    ).toEqual([
      { day: 0, channel: "email", label: "Intro" },
      { day: 7, channel: "linkedin", label: "Note" },
    ]);
    expect(cleanSection("rubric", [{ line: " Go ", detail: " ", weight: 5 }])).toEqual([{ line: "Go", detail: "", weight: 5 }]);
  });

  it("summarises the rubric", () => {
    const lines = [{ weight: 35 }, { weight: 25 }, { weight: 0 }];
    expect(rubricTotal(lines)).toBe(60);
    expect(weightWidth(35, lines)).toBe(100);
    expect(weightWidth(25, lines)).toBe(71);
    expect(weightWidth(5, [{ weight: 0 }])).toBe(0);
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
    expect(proposalOutcome({ status: "withdrawn", accepted: null })).toBe("Parley withdrew this suggestion.");
  });

  it("reads a file's preview and, once opened, its whole text", () => {
    expect(toFileData({ file_key: "k1", name: "jd.pdf", pages: 2, lines: ["One", "Two"], text: null }, "file:k1")).toEqual({
      key: "k1",
      name: "jd.pdf",
      pages: 2,
      preview: "One\nTwo",
      text: null,
    });
    expect(toFileData({ text: "All of it" }, "file:k2")).toMatchObject({ key: "k2", name: "Attached file", preview: "All of it", text: "All of it" });
    expect(pagesLabel(1)).toBe("1 page");
    expect(pagesLabel(3)).toBe("3 pages");
    expect(pagesLabel(null)).toBe("");
  });

  it("links an unknown card to its search", () => {
    expect(unknownCardHref("search:s1:proposed")).toBe("/searches/s1");
    expect(unknownCardHref("candidate:c1")).toBeNull();
  });
});
