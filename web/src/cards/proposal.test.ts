/* The proposal card's lines are what a recruiter reads before accepting a change Parley suggests,
   including a higher provider credit allowance or more autonomy over what is sent, so each kind
   of change has to read as what it does. */

import { describe, expect, it } from "vitest";

import { asProposal, changeLines, proposalOutcome } from "./proposal";

describe("asProposal", () => {
  it("accepts a card with its id, reason and status, and defaults a missing change", () => {
    expect(asProposal({ decision_id: "d1", why: "Ran out", status: "open" })).toMatchObject({
      decision_id: "d1",
      change: {},
    });
    expect(asProposal({ decision_id: "d1", why: "w", status: "open", change: { credits: 200 } })?.change).toEqual({
      credits: 200,
    });
  });

  it("refuses anything that isn't a proposal", () => {
    expect(asProposal(null)).toBeNull();
    expect(asProposal("proposal")).toBeNull();
    expect(asProposal({ decision_id: "d1", status: "open" })).toBeNull();
    expect(asProposal({ decision_id: 1, why: "w", status: "open" })).toBeNull();
  });
});

describe("changeLines", () => {
  it("says what a credit raise and an autonomy change do", () => {
    expect(changeLines({ credits: 1000 })).toEqual(["Provider credits: 1000"]);
    expect(changeLines({ autonomy: "autopilot" })).toEqual(["Autonomy: Autopilot"]);
    expect(changeLines({ autonomy: "everything" })).toEqual(["Autonomy: Review everything"]);
    // A level the web app doesn't know yet still shows, rather than reading as nothing.
    expect(changeLines({ autonomy: "newlevel" })).toEqual(["Autonomy: newlevel"]);
  });

  it("lists the rubric with weights, skipping lines it can't read", () => {
    const rubric = [{ line: "Payments domain", weight: 40 }, { line: "Python" }, { weight: 10 }, null];
    expect(changeLines({ rubric })).toEqual(["Rubric: Payments domain 40%, Python"]);
    expect(changeLines({ rubric: "not a list" })).toEqual(["Rubric: "]);
  });

  it("summarises the sequence and the targets", () => {
    const sequence = [
      { day: 0, channel: "email", label: "Intro" },
      { day: 4, channel: "email", label: "Follow-up" },
    ];
    expect(changeLines({ sequence, line: 70, target: 12 })).toEqual([
      "Sequence: 2 steps over 4 days",
      "Fit line: 70",
      "People in outreach: 12",
    ]);
    expect(changeLines({ sequence: "bad" })).toEqual(["Sequence: No steps yet"]);
  });

  it("lists hand-off rules, guidance and who to look for", () => {
    expect(changeLines({ handoff: ["Pay questions", 3], guidance: ["Keep it short"] })).toEqual([
      "Hand off when: Pay questions",
      "Guidance: Keep it short",
    ]);
    expect(changeLines({ criteria: { must: ["Go"], exclude: ["Fernpay"] } })).toEqual([
      "Who to look for: must have Go; leave out Fernpay",
    ]);
    expect(changeLines({ criteria: null })).toEqual(["Who to look for"]);
  });

  it("names any other change by its key", () => {
    expect(changeLines({ daily_limit: 40, quiet_hours: { from: "19:00" } })).toEqual([
      "Daily limit: 40",
      "Quiet hours: changed",
    ]);
  });
});

describe("proposalOutcome", () => {
  it("says how an answered proposal ended", () => {
    expect(proposalOutcome({ status: "open", accepted: null })).toBe("");
    expect(proposalOutcome({ status: "withdrawn", accepted: null })).toBe("Parley withdrew this suggestion.");
    expect(proposalOutcome({ status: "resolved", accepted: true })).toBe("Accepted.");
    expect(proposalOutcome({ status: "resolved", accepted: false })).toBe("Dismissed.");
  });
});
