import { describe, expect, it } from "vitest";

import {
  autonomyLine,
  cleanRules,
  defaultRules,
  defaultTimeZone,
  isTime,
  quietHoursLength,
  rulesEqual,
  rulesErrorsFrom,
  sendingNote,
  sequenceSummary,
  validateRules,
} from "./rules";

const base = () => defaultRules("Avery Chen", "America/Toronto");

describe("defaults and normalizing", () => {
  it("matches the data model's example rules", () => {
    expect(base()).toEqual({
      autonomy: "intros",
      target: 20,
      sequence: [
        { day: 0, channel: "email", label: "Intro" },
        { day: 3, channel: "email", label: "Follow-up" },
        { day: 7, channel: "linkedin", label: "Note" },
      ],
      answers: ["not_now", "question", "opt_out"],
      handoff: ["asks about pay", "asks about visas or terms", "asks to speak to a person"],
      daily_limit: 40,
      quiet_hours: { from: "19:00", to: "08:00", tz: "America/Toronto" },
      exclude: { companies: [], domains: [] },
      footer: { name: "Avery Chen", address: "" },
      brief_at: "07:00",
      credits: 500,
    });
  });

  it("uses the browser zone only when it's in Canada or the US", () => {
    expect(defaultTimeZone("America/Vancouver")).toBe("America/Vancouver");
    expect(defaultTimeZone("Europe/London")).toBe("America/Toronto");
  });
});

describe("validateRules", () => {
  it("passes the defaults", () => {
    expect(validateRules(base())).toEqual({});
  });

  it("bounds the target, checks the sequence and the domains to leave out", () => {
    expect(validateRules({ ...base(), target: 0 }).target).toBeDefined();
    expect(validateRules({ ...base(), target: 201 }).target).toBeDefined();
    expect(validateRules({ ...base(), sequence: [] }).sequence).toBe("Add at least one step.");
    expect(validateRules({ ...base(), sequence: [{ day: 61, channel: "email", label: "" }] }).sequence).toBeDefined();
    expect(validateRules({ ...base(), exclude: { companies: [], domains: ["acme"] } }).exclude).toMatch(/isn't a domain/);
    expect(validateRules({ ...base(), exclude: { companies: ["Acme"], domains: ["acme.com"] } }).exclude).toBeUndefined();
  });

  it("bounds the daily limit", () => {
    expect(validateRules({ ...base(), daily_limit: 0 }).daily_limit).toBeDefined();
    expect(validateRules({ ...base(), daily_limit: 201 }).daily_limit).toBeDefined();
    expect(validateRules({ ...base(), daily_limit: 2.5 }).daily_limit).toBeDefined();
    expect(validateRules({ ...base(), daily_limit: 200 }).daily_limit).toBeUndefined();
  });

  it("checks times, equal quiet hours and the zone", () => {
    const r = base();
    expect(validateRules({ ...r, quiet_hours: { ...r.quiet_hours, from: "7pm" } }).quiet_from).toBeDefined();
    // The same start and end mean no quiet hours.
    expect(validateRules({ ...r, quiet_hours: { ...r.quiet_hours, to: "19:00" } }).quiet_to).toBeUndefined();
    expect(validateRules({ ...r, quiet_hours: { ...r.quiet_hours, tz: "Europe/Paris" } }).tz).toBeDefined();
    expect(validateRules({ ...r, brief_at: "25:00" }).brief_at).toBeDefined();
  });

  it("needs a footer name and no blank hand-off rules", () => {
    expect(validateRules({ ...base(), footer: { name: " ", address: "" } }).footer_name).toBeDefined();
    expect(validateRules({ ...base(), handoff: ["asks about pay", " "] }).handoff).toBeDefined();
  });
});

describe("helpers", () => {
  it("isTime", () => {
    expect(isTime("00:00")).toBe(true);
    expect(isTime("23:59")).toBe(true);
    expect(isTime("24:00")).toBe(false);
    expect(isTime("7:00")).toBe(false);
  });

  it("cleanRules trims, drops duplicates and puts the sequence in day order", () => {
    const cleaned = cleanRules({
      ...base(),
      handoff: [" asks about pay ", "Asks about pay", "", "wants to reschedule"],
      sequence: [
        { day: 4, channel: "email", label: " Follow-up " },
        { day: 0, channel: "email", label: "Intro" },
      ],
      exclude: { companies: [" Acme ", "acme", ""], domains: ["Acme.com", "acme.com "] },
      footer: { name: " Avery ", address: " 1 Main St " },
    });
    expect(cleaned.handoff).toEqual(["asks about pay", "wants to reschedule"]);
    expect(cleaned.sequence.map((s) => [s.day, s.label])).toEqual([
      [0, "Intro"],
      [4, "Follow-up"],
    ]);
    expect(cleaned.exclude).toEqual({ companies: ["Acme"], domains: ["acme.com"] });
    expect(cleaned.footer).toEqual({ name: "Avery", address: "1 Main St" });
  });

  it("rulesEqual ignores whitespace-only differences", () => {
    expect(rulesEqual(base(), { ...base(), footer: { name: "Avery Chen ", address: "" } })).toBe(true);
    expect(rulesEqual(base(), { ...base(), daily_limit: 41 })).toBe(false);
  });

  it("quietHoursLength wraps past midnight", () => {
    expect(quietHoursLength("19:00", "08:00")).toBe(13);
    expect(quietHoursLength("12:00", "13:30")).toBe(1.5);
  });

  it("describes each autonomy level under the composer", () => {
    expect(autonomyLine("everything")).toBe("You approve every person, message and answer");
    expect(autonomyLine("intros")).toMatch(/Follow-ups send on schedule/);
    expect(autonomyLine("autopilot")).toMatch(/only exceptions/);
    expect(sendingNote("everything")).toMatch(/until you approve it/);
    expect(sendingNote("autopilot")).toMatch(/grace period/);
  });

  it("summarises a sequence", () => {
    expect(sequenceSummary(base().sequence)).toBe("3 steps over 7 days");
    expect(sequenceSummary([{ day: 0, channel: "email", label: "" }])).toBe("1 step on day 0");
    expect(sequenceSummary([])).toBe("No steps yet");
  });
});

describe("rulesErrorsFrom", () => {
  it("puts each refusal from the API under the field it's about", () => {
    const errors = rulesErrorsFrom([
      { loc: ["body", "brief_at"], msg: "Value error, Use a 24-hour time such as 08:00" },
      { loc: ["body", "quiet_hours", "tz"], msg: "Value error, Use a time zone name such as America/Toronto" },
      { loc: ["body", "handoff", 2], msg: "String should have at most 200 characters" },
      { loc: ["body", "footer", "name"], msg: "too long." },
    ]);
    expect(errors).toEqual({
      brief_at: "Use a 24-hour time such as 08:00.",
      tz: "Use a time zone name such as America/Toronto.",
      handoff: "String should have at most 200 characters.",
      footer_name: "Too long.",
    });
  });

  it("ignores what isn't a list of field errors", () => {
    expect(rulesErrorsFrom({ code: "action_refused", message: "No" })).toEqual({});
    expect(rulesErrorsFrom([{ loc: ["body", "unknown"], msg: "Extra inputs are not permitted" }, null, "x"])).toEqual({});
  });
});
