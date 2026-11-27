import { describe, expect, it } from "vitest";

import { avatarHue, firstName, formatDayLine, initials, needLabel, todayQuestion } from "./format";

describe("formatDayLine", () => {
  it("writes the weekday, month and day", () => {
    expect(formatDayLine(new Date(2026, 10, 27))).toBe("Friday, November 27");
  });
});

describe("names", () => {
  it("firstName", () => {
    expect(firstName("Avery Chen")).toBe("Avery");
    expect(firstName("  ", "riley@x.co")).toBe("Riley");
    expect(firstName("", "")).toBe("");
  });

  it("initials", () => {
    expect(initials("Avery Chen")).toBe("AC");
    expect(initials("Mary Ann de la Cruz")).toBe("MC");
    expect(initials("Cher")).toBe("CH");
    expect(initials("", "sam@x.co")).toBe("SA");
    expect(initials("", "")).toBe("?");
  });

  it("todayQuestion", () => {
    expect(todayQuestion("Avery Chen")).toBe("What should we work on, Avery?");
    expect(todayQuestion("", "")).toBe("What should we work on?");
  });

  it("avatarHue is stable and in range", () => {
    expect(avatarHue("avery@x.co")).toBe(avatarHue("avery@x.co"));
    for (const seed of ["a", "bb", "Avery Chen", ""]) {
      const hue = avatarHue(seed);
      expect(hue).toBeGreaterThanOrEqual(0);
      expect(hue).toBeLessThan(360);
    }
  });

  it("needLabel agrees in number", () => {
    expect(needLabel(1)).toBe("1 needs you");
    expect(needLabel(7)).toBe("7 need you");
  });
});
