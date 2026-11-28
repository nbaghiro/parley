import { describe, expect, it } from "vitest";

import { checkCode, checkEmail, checkName, cleanCode, collect, cooldownLeft } from "./validate";

describe("auth form checks", () => {
  it("checkEmail", () => {
    expect(checkEmail("")).toMatch(/Enter your email/);
    expect(checkEmail("avery")).toMatch(/valid email/);
    expect(checkEmail(" avery@northwind.example ")).toBeUndefined();
  });

  it("checkName", () => {
    expect(checkName("  ")).toBeDefined();
    expect(checkName("Avery")).toBeUndefined();
  });

  it("cleans and checks a one-time code", () => {
    expect(cleanCode(" 123-456 ")).toBe("123456");
    expect(cleanCode("1234567")).toBe("123456");
    expect(checkCode("")).toBe("Enter the code from the email.");
    expect(checkCode("12a3")).toBe("The code has 6 digits.");
    expect(checkCode("123 456")).toBeUndefined();
  });

  it("counts down before another code can be sent", () => {
    expect(cooldownLeft(null, 1000)).toBe(0);
    expect(cooldownLeft(0, 0)).toBe(30);
    expect(cooldownLeft(0, 29_001)).toBe(1);
    expect(cooldownLeft(0, 30_000)).toBe(0);
    expect(cooldownLeft(0, 90_000, 60)).toBe(0);
  });

  it("collect keeps only failures", () => {
    expect(collect({ a: undefined, b: "Bad." })).toEqual({ b: "Bad." });
  });
});
