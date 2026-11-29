import { describe, expect, it } from "vitest";

import {
  approvalLine,
  cleanRules,
  defaultRules,
  defaultTimeZone,
  isTime,
  quietHoursLength,
  rulesEqual,
  rulesErrorsFrom,
  validateRules,
} from "./rules";

const base = () => defaultRules("Avery Chen", "America/Toronto");

describe("defaults and normalizing", () => {
  it("matches the plan's example rules", () => {
    expect(base()).toEqual({
      approval: "every_message",
      daily_limit: 40,
      quiet_hours: { from: "19:00", to: "08:00", tz: "America/Toronto" },
      handoff: ["asks about pay", "asks to speak to a person", "wants to reschedule"],
      footer: { name: "Avery Chen", address: "" },
      brief_at: "07:00",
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

  it("cleanRules trims and drops duplicate hand-off rules", () => {
    const cleaned = cleanRules({
      ...base(),
      handoff: [" asks about pay ", "Asks about pay", "", "wants to reschedule"],
      footer: { name: " Avery ", address: " 1 Main St " },
    });
    expect(cleaned.handoff).toEqual(["asks about pay", "wants to reschedule"]);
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

  it("approvalLine describes each mode", () => {
    expect(approvalLine("every_message")).toBe("You approve every message before it sends");
    expect(approvalLine("intro_only")).toMatch(/follow-ups send on schedule/);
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
