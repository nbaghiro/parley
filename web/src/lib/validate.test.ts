import { describe, expect, it } from "vitest";

import { checkConfirm, checkEmail, checkName, checkPassword, collect } from "./validate";

describe("auth form checks", () => {
  it("checkEmail", () => {
    expect(checkEmail("")).toMatch(/Enter your email/);
    expect(checkEmail("avery")).toMatch(/valid email/);
    expect(checkEmail(" avery@northwind.example ")).toBeUndefined();
  });

  it("checkPassword", () => {
    expect(checkPassword("")).toBe("Enter a password.");
    expect(checkPassword("1234567")).toBe("Use at least 8 characters.");
    expect(checkPassword("12345678")).toBeUndefined();
  });

  it("checkName and checkConfirm", () => {
    expect(checkName("  ")).toBeDefined();
    expect(checkName("Avery")).toBeUndefined();
    expect(checkConfirm("a", "b")).toBeDefined();
    expect(checkConfirm("a", "a")).toBeUndefined();
  });

  it("collect keeps only failures", () => {
    expect(collect({ a: undefined, b: "Bad." })).toEqual({ b: "Bad." });
  });
});
