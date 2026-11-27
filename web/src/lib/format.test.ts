import { describe, expect, it } from "vitest";

import { formatDayLine } from "./format";

describe("formatDayLine", () => {
  it("writes the weekday, month and day", () => {
    expect(formatDayLine(new Date(2026, 10, 27))).toBe("Friday, November 27");
  });
});
