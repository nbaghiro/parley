import { afterEach, describe, expect, it } from "vitest";

import { matchRoute, navigate, redirectFor, safeNext, signInPath } from "./router";

afterEach(() => window.history.replaceState(null, "", "/"));

describe("matchRoute", () => {
  it("matches the fixed routes, with or without a trailing slash", () => {
    expect(matchRoute("/")).toEqual({ name: "today" });
    expect(matchRoute("/settings")).toEqual({ name: "settings" });
    expect(matchRoute("/settings/")).toEqual({ name: "settings" });
    expect(matchRoute("/dev/cards")).toEqual({ name: "devCards" });
  });

  it("reads a search id", () => {
    expect(matchRoute("/searches/0193a%2Fb")).toEqual({ name: "search", id: "0193a/b" });
  });

  it("falls back to not found", () => {
    expect(matchRoute("/nope")).toEqual({ name: "notFound" });
    expect(matchRoute("/searches/a/b")).toEqual({ name: "notFound" });
  });
});

describe("safeNext", () => {
  it("allows in-app paths", () => {
    expect(safeNext("/settings")).toBe("/settings");
    expect(safeNext("/searches/abc?x=1")).toBe("/searches/abc?x=1");
  });

  it("refuses other sites and auth pages", () => {
    expect(safeNext("https://evil.example")).toBe("/");
    expect(safeNext("//evil.example")).toBe("/");
    expect(safeNext("/\\evil.example")).toBe("/");
    expect(safeNext("/signin")).toBe("/");
    expect(safeNext(null)).toBe("/");
  });
});

describe("signInPath and redirectFor", () => {
  it("remembers where the visitor was going", () => {
    expect(signInPath("/")).toBe("/signin");
    expect(signInPath("/settings")).toBe("/signin?next=%2Fsettings");
  });

  it("sends signed-out visitors to sign in and signed-in ones away from it", () => {
    expect(redirectFor({ name: "settings" }, "anon", "/settings")).toBe("/signin?next=%2Fsettings");
    expect(redirectFor({ name: "signin" }, "anon", "/signin")).toBeNull();
    expect(redirectFor({ name: "verify" }, "authed", "/verify?token=x")).toBeNull();
    expect(redirectFor({ name: "signin" }, "authed", "/signin")).toBe("/");
    expect(redirectFor({ name: "today" }, "loading", "/")).toBeNull();
    expect(redirectFor({ name: "today" }, "offline", "/")).toBeNull();
  });
});

describe("navigate", () => {
  it("pushes and replaces history entries", () => {
    const before = window.history.length;
    navigate("/settings");
    expect(window.location.pathname).toBe("/settings");
    expect(window.history.length).toBe(before + 1);
    navigate("/rules", { replace: true });
    expect(window.location.pathname).toBe("/rules");
    expect(window.history.length).toBe(before + 1);
  });
});
