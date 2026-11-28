import { describe, expect, it, vi } from "vitest";

import { AuthFailure, DEV_NEON_AUTH_URL, NOT_CONFIGURED, createAuth, neonUrlFor } from "./index";

const MAIN = "https://ep-broad-sound-be9vgz2a.neonauth.c-9.us-east-2.aws.neon.tech/neondb/auth";

describe("neonUrlFor", () => {
  it("falls back to the dev branch in development", () => {
    expect(neonUrlFor(undefined, false)).toBe(DEV_NEON_AUTH_URL);
    expect(neonUrlFor("  ", false)).toBe(DEV_NEON_AUTH_URL);
    expect(neonUrlFor(MAIN, false)).toBe(MAIN);
  });

  it("never falls back to the dev branch in a production build", () => {
    expect(neonUrlFor(undefined, true)).toBeNull();
    expect(neonUrlFor("", true)).toBeNull();
    expect(neonUrlFor(DEV_NEON_AUTH_URL, true)).toBeNull();
    expect(neonUrlFor(`${DEV_NEON_AUTH_URL}/`, true)).toBeNull();
    expect(neonUrlFor(MAIN, true)).toBe(MAIN);
  });
});

describe("createAuth in a production build", () => {
  it("refuses every sign-in when the URL is the dev branch's", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    const auth = createAuth("neon", DEV_NEON_AUTH_URL, true);
    expect(logged).toHaveBeenCalled();
    if (auth.kind !== "neon") throw new Error("expected the neon client");
    await expect(auth.getToken()).resolves.toBeNull();
    await expect(auth.sendCode("avery@example.com")).rejects.toEqual(new AuthFailure(NOT_CONFIGURED, "not_configured"));
    await expect(auth.google("/auth/callback")).rejects.toBeInstanceOf(AuthFailure);
    await expect(auth.verifyCode({ email: "avery@example.com", code: "1" })).rejects.toThrow(NOT_CONFIGURED);
  });

  it("refuses when the URL is unset", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const auth = createAuth("neon", undefined, true);
    if (auth.kind !== "neon") throw new Error("expected the neon client");
    await expect(auth.sendCode("avery@example.com")).rejects.toThrow(NOT_CONFIGURED);
  });
});
