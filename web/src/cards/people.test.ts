import { describe, expect, it } from "vitest";

import {
  MOVES,
  actedNote,
  canDecide,
  canMove,
  careerRange,
  filterOf,
  fitLabel,
  fitScore,
  originLabel,
  peopleEmpty,
  peopleTitle,
  personKey,
  roleLine,
  selectionNote,
  shownLabel,
  stageNote,
  toFit,
  toPeopleData,
  toPersonData,
  toReach,
  verdictCounts,
} from "./people";

describe("toPeopleData", () => {
  it("reads rows, the total and the filter from the card", () => {
    const people = toPeopleData(
      {
        search_id: "s1",
        filter: "proposed",
        total: 6,
        line: 80,
        rows: [
          { id: "c1", name: "Maya Okafor", title: "Staff Engineer", company: "Lumen Pay", years: 9, location: "Toronto", fit: 91.6, reason: "Ledger work", reach: { email: "m@x.example", email_status: "verified", linkedin: "https://linkedin.com/in/m" } },
          { candidate_id: "c2", name: "Daniel Reyes", profile: { title: "Engineer", company: "Brightledger", years: 7 }, score: 87, why: "Payouts" },
          { name: "No id, dropped" },
        ],
      },
      "search:s1:proposed",
    );
    expect(people).toMatchObject({ searchId: "s1", filter: "proposed", total: 6, line: 80 });
    expect(people.rows).toHaveLength(2);
    expect(people.rows[0]).toMatchObject({ id: "c1", fit: 92, reason: "Ledger work", stage: "new", reach: { emailStatus: "verified" } });
    expect(people.rows[1]).toMatchObject({ id: "c2", title: "Engineer", company: "Brightledger", years: 7, fit: 87, reason: "Payouts" });
  });

  it("falls back to the ref for the search and filter, and never shows a total below the rows", () => {
    const people = toPeopleData({ rows: [{ id: "c1", name: "A" }], total: 0 }, "search:s9:approved:4");
    expect(people).toMatchObject({ searchId: "s9", filter: "approved", total: 1 });
    expect(filterOf("search:s9")).toBe("");
    expect(toPeopleData({}, "search:s9").filter).toBe("proposed");
  });

  it("reads a closed search as closed, and anything else as open", () => {
    expect(toPeopleData({ search_status: "closed" }, "search:s1").closed).toBe(true);
    expect(toPeopleData({ search_status: "live" }, "search:s1").closed).toBe(false);
    expect(toPeopleData({}, "search:s1").closed).toBe(false);
  });
});

describe("toPersonData", () => {
  it("reads a candidate whether it's nested or flat", () => {
    const flat = toPersonData(
      {
        id: "c1",
        name: "Maya Okafor",
        profile: { title: "Staff Engineer", company: "Lumen Pay", location: "Toronto", years: 9, skills: ["Go"], career: [{ from: "2021", to: null, title: "Staff Engineer", company: "Lumen Pay" }] },
        verdicts: [{ line: "Payments", result: "met", evidence: "Ledger" }, { line: "Go", result: "partial" }, { line: "", result: "met" }, { line: "Odd", result: "nope" }],
        stage: "new",
        fit: 92,
        line: 80,
        origin: { kind: "pdl", fetched_at: "2026-11-01T00:00:00Z" },
        email: "maya@lumen.example",
      },
      "candidate:c1",
    );
    expect(flat).toMatchObject({ id: "c1", title: "Staff Engineer", skills: ["Go"], proposed: true, reach: { email: "maya@lumen.example", emailStatus: "found" } });
    expect(flat.verdicts.map((v) => v.result)).toEqual(["met", "partial", null]);
    expect(flat.career).toEqual([{ from: "2021", to: null, title: "Staff Engineer", company: "Lumen Pay", detail: "" }]);

    const nested = toPersonData({ candidate: { id: "c2", name: "Daniel", stage: "approved" }, fit: 70, line: 80 }, "candidate:c2");
    expect(nested).toMatchObject({ id: "c2", name: "Daniel", stage: "approved", fit: 70, proposed: false });
    expect(toPersonData({}, "candidate:c3")).toMatchObject({ id: "c3", name: "Unnamed candidate", stage: "new", origin: { kind: "paste" } });
  });

  it("takes the API's proposed flag over working it out", () => {
    expect(toPersonData({ stage: "new", fit: 50, line: 80, proposed: true }, "candidate:x").proposed).toBe(true);
  });
});

describe("toReach and toFit", () => {
  it("reads every shape of reach", () => {
    expect(toReach({ email: { address: "a@b.example", status: "risky" }, linkedin: true }, { linkedin: "https://l/in/a" })).toEqual({
      email: "a@b.example",
      emailStatus: "risky",
      linkedin: "https://l/in/a",
    });
    expect(toReach(null, {})).toEqual({ email: null, emailStatus: "missing", linkedin: null });
    expect(toReach({ email: "", email_status: "verified" })).toEqual({ email: null, emailStatus: "missing", linkedin: null });
  });

  it("clamps fit to a whole number from 0 to 100", () => {
    expect([toFit(-4), toFit(101), toFit("77.5"), toFit(null), toFit("x")]).toEqual([0, 100, 78, null, null]);
    expect(fitLabel(null)).toBe("not scored yet");
    expect(fitLabel(80)).toBe("fit 80");
  });
});

describe("decisions", () => {
  it("follow the API's approve, skip and undo rules, and its can_ flags win", () => {
    expect(canDecide("new", "approve")).toBe(true);
    expect(canDecide("approved", "approve")).toBe(false);
    expect(canDecide("approved", "undo")).toBe(true);
    expect(canDecide("contacted", "skip")).toBe(false);
    const none = { pause: false, resume: false, sendNow: false, cancel: false, takeOver: false };
    expect(toPersonData({ stage: "new" }, "candidate:x").can).toEqual({ approve: true, skip: true, undo: false, resolve: false, logReply: false, ...none });
    // A closed search allows nothing, whatever the stage.
    expect(toPersonData({ stage: "new", can_approve: false, can_skip: false, can_undo: false }, "candidate:x").can).toEqual({ approve: false, skip: false, undo: false, resolve: false, logReply: false, ...none });
    expect(toPersonData({ stage: "handed_off", can_resolve: true }, "candidate:x").can.resolve).toBe(true);
    expect(toPersonData({ stage: "contacted", can_log_reply: true }, "candidate:x").can.logReply).toBe(true);
    const running = toPersonData(
      {
        stage: "contacted",
        person_id: "p1",
        can_pause: true,
        can_send_now: true,
        next_step: { kind: "send", label: "Follow-up", at: null, message_id: "m1", decision_id: null },
        next_step_line: "Follow-up sends Thu 9:00 unless Maya replies",
        waiting_message_id: "m1",
        do_not_contact: null,
      },
      "candidate:x",
    );
    expect(running).toMatchObject({
      personId: "p1",
      nextStepKind: "send",
      nextStepLine: "Follow-up sends Thu 9:00 unless Maya replies",
      waitingMessageId: "m1",
      paused: false,
      doNotContact: null,
    });
    expect(running.can).toMatchObject({ pause: true, sendNow: true, resume: false });
    expect(actedNote("undo", 2)).toBe("Moved 2 people back to waiting.");
  });
});

describe("stage moves", () => {
  it("matches the API's table", () => {
    expect(canMove("new", "approved")).toBe(true);
    expect(canMove("skipped", "approved")).toBe(true);
    expect(canMove("approved", "skipped")).toBe(true);
    expect(canMove("contacted", "approved")).toBe(false);
    expect(canMove("contacted", "skipped")).toBe(false);
    expect(MOVES.declined).toEqual([]);
  });
});

describe("labels", () => {
  it("writes the people card's title, empty state, shown and selection lines", () => {
    expect(peopleTitle("proposed", 2)).toBe("2 proposed people");
    expect(peopleTitle("proposed", 1)).toBe("1 proposed person");
    expect(peopleTitle("approved", 3)).toBe("3 approved people");
    expect(peopleTitle("", 1)).toBe("1 person");
    expect(peopleTitle("all", 4)).toBe("4 people");
    expect(peopleEmpty("proposed")).toMatch(/^No one is waiting for your approval\./);
    expect(shownLabel(4, 12)).toBe("top 4 shown");
    expect(shownLabel(4, 4)).toBe("");
    expect(selectionNote(2, 4, 12)).toBe("+8 more · 2 selected");
    expect(selectionNote(0, 2, 2)).toBe("0 selected");
    expect(actedNote("approve", 1)).toBe("Approved 1 person.");
    expect(actedNote("skip", 3)).toBe("Skipped 3 people.");
  });

  it("writes the line under a name", () => {
    expect(roleLine({ title: "Staff Engineer", company: "Lumen Pay", years: 9, location: "Toronto" })).toBe("Staff Engineer at Lumen Pay · 9 yrs · Toronto");
    expect(roleLine({ title: "", company: "Lumen Pay", years: 1, location: "" })).toBe("Lumen Pay · 1 yr");
    expect(roleLine({ title: "", company: "", years: null, location: "" })).toBe("");
  });

  it("writes career ranges, origins and stage notes", () => {
    expect(careerRange({ from: "2021", to: null })).toBe("2021 to now");
    expect(careerRange({ from: "2016", to: "2019" })).toBe("2016 to 2019");
    expect(careerRange({ from: "2019", to: "2019" })).toBe("2019");
    expect(careerRange({ from: "", to: "2019" })).toBe("Until 2019");
    expect(careerRange({ from: "", to: null })).toBe("");
    const now = new Date("2026-11-28T00:00:00Z");
    expect(originLabel({ kind: "export", fetchedAt: "2026-11-10T12:00:00Z" }, now)).toBe("LinkedIn CSV export, Nov 10");
    expect(originLabel({ kind: "pdl", fetchedAt: "2025-03-02T12:00:00Z" }, now)).toBe("People Data Labs, Mar 2, 2025");
    expect(originLabel({ kind: "mystery", fetchedAt: null }, now)).toBe("Added by you");
    expect(stageNote({ stage: "new", proposed: true })).toEqual({ text: "Waiting for your approval", need: true });
    expect(stageNote({ stage: "new", proposed: false })).toEqual({ text: "Below the fit line", need: false });
    expect(stageNote({ stage: "handed_off", proposed: false })).toEqual({ text: "Handed to you", need: true });
    expect(stageNote({ stage: "handed_off", proposed: false, can: { resolve: true } })).toEqual({ text: "Handed to you", need: true });
    // Marked done: still the recruiter's, but no longer waiting.
    expect(stageNote({ stage: "handed_off", proposed: false, can: { resolve: false } })).toEqual({ text: "Handed off", need: false });
    expect(stageNote({ stage: "approved", proposed: false })).toEqual({ text: "Approved", need: false });
  });
});

describe("fitScore", () => {
  const rubric = [
    { line: "Payments", weight: 35 },
    { line: "Go or Java", weight: 25 },
    { line: "Seniority", weight: 25 },
    { line: "Location", weight: 15 },
  ];

  it("weights met as 1, partial as 0.5 and missed as 0", () => {
    expect(
      fitScore(
        [
          { line: "Payments", result: "met" },
          { line: "go or java", result: "partial" },
          { line: "Seniority", result: "met" },
          { line: "Location", result: "missed" },
        ],
        rubric,
      ),
    ).toBe(73);
    expect(fitScore([], rubric)).toBe(0);
    expect(fitScore([{ line: "Payments", result: "met" }], [])).toBe(0);
  });

  it("counts verdicts", () => {
    expect(verdictCounts([{ line: "a", result: "met", evidence: "", weight: null }, { line: "b", result: "missed", evidence: "", weight: null }])).toEqual({ met: 1, partial: 0, missed: 1 });
    expect(personKey("c1")).toBe("person:candidate:c1");
  });
});
