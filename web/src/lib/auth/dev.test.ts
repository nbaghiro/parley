import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { fakeApi } from "@/test/fakeApi";
import { jwt } from "@/test/jwt";

import { DEV_SESSION_KEY, createDevAuth, mintDevToken } from "./dev";
import { FAKE_GOOGLE_FAILS_KEY, FAKE_NEON_CODE, FAKE_NEON_SESSION_KEY, createFakeNeonAuth } from "./fakeNeon";
import { createAuth, providerFromEnv } from "./index";
import { describeAuthError } from "./neon";
import { AuthFailure } from "./types";

let restore: (() => void) | undefined;

beforeEach(() => localStorage.clear());
afterEach(() => {
  restore?.();
  restore = undefined;
});

const future = () => Math.floor(Date.now() / 1000) + 900;

describe("the dev adapter", () => {
  it("mints a token for the account, remembers it and signs out", async () => {
    const token = jwt({ sub: "dev|a", exp: future() });
    const api = fakeApi({ "POST /api/dev/token": { body: { token } } });
    restore = api.restore;
    const auth = createDevAuth();
    expect(await auth.getToken()).toBeNull();
    await auth.signInAs({ email: "demo.fresh@example.com", name: "Avery Chen" });
    expect(await auth.getToken()).toBe(token);
    expect(api.calls[0]?.body).toEqual({ email: "demo.fresh@example.com", name: "Avery Chen" });
    expect(JSON.parse(localStorage.getItem(DEV_SESSION_KEY)!)).toMatchObject({ email: "demo.fresh@example.com", token });

    // A new page load reads the remembered session.
    expect(await createDevAuth().getToken()).toBe(token);

    await auth.signOut();
    expect(await auth.getToken()).toBeNull();
    expect(localStorage.getItem(DEV_SESSION_KEY)).toBeNull();
  });

  it("mints a new token when the remembered one is about to expire", async () => {
    const old = jwt({ sub: "dev|a", exp: Math.floor(Date.now() / 1000) + 10 });
    const fresh = jwt({ sub: "dev|a", exp: future() });
    localStorage.setItem(DEV_SESSION_KEY, JSON.stringify({ email: "a@x.co", name: "A", token: old }));
    restore = fakeApi({ "POST /api/dev/token": { body: { token: fresh } } }).restore;
    expect(await createDevAuth().getToken()).toBe(fresh);
  });

  it("explains a missing dev issuer and an API that isn't running", async () => {
    restore = fakeApi({}).restore;
    await expect(mintDevToken("a@x.co", "A")).rejects.toMatchObject({ code: "no_dev_issuer" });
    restore();
    restore = fakeApi({ "POST /api/dev/token": { status: 502 } }).restore;
    await expect(mintDevToken("a@x.co", "A")).rejects.toThrow(/can't be reached/);
    restore();
    restore = fakeApi({ "POST /api/dev/token": { body: {} } }).restore;
    await expect(mintDevToken("a@x.co", "A")).rejects.toBeInstanceOf(AuthFailure);
  });

  it("ignores a remembered session it can't read", async () => {
    localStorage.setItem(DEV_SESSION_KEY, "{not json");
    expect(await createDevAuth().getToken()).toBeNull();
  });
});

describe("choosing the auth client", () => {
  it("uses the dev adapter only when asked", () => {
    expect(providerFromEnv("dev")).toBe("dev");
    expect(providerFromEnv(" DEV ")).toBe("dev");
    expect(providerFromEnv(undefined)).toBe("neon");
    expect(providerFromEnv("neon")).toBe("neon");
    expect(providerFromEnv("fake-neon")).toBe("fake-neon");
    expect(createAuth("fake-neon", undefined).kind).toBe("neon");
    expect(createAuth("dev", undefined).kind).toBe("dev");
    expect(createAuth("neon", "").kind).toBe("neon");
  });
});

describe("Neon Auth errors", () => {
  it("maps Better Auth codes to copy", () => {
    expect(describeAuthError({ code: "INVALID_OTP" }, "x")).toMatch(/^That code isn't right/);
    expect(describeAuthError({ code: "OTP_EXPIRED" }, "x")).toBe("That code has expired. Send a new one.");
    expect(describeAuthError({ status: 429 }, "x")).toMatch(/^Too many attempts/);
    expect(describeAuthError({ code: "SOMETHING_ELSE" }, "Fallback.")).toBe("Fallback.");
    expect(describeAuthError(null, "Fallback.")).toBe("Fallback.");
  });
});

describe("the fake Neon adapter", () => {
  it("signs in with the fixed code and refuses others the way Neon does", async () => {
    const token = jwt({ sub: "dev|a", exp: future() });
    const api = fakeApi({ "POST /api/dev/token": { body: { token } } });
    restore = api.restore;
    const auth = createFakeNeonAuth();
    if (auth.kind !== "neon") throw new Error("expected a Neon client");
    await auth.sendCode("Avery@Example.com");
    await expect(auth.verifyCode({ email: "avery@example.com", code: "111111" })).rejects.toThrow(/isn't right/);
    await expect(auth.verifyCode({ email: "avery@example.com", code: "000000" })).rejects.toThrow(/expired/);
    await auth.verifyCode({ email: "avery@example.com", code: FAKE_NEON_CODE, name: "Avery Chen" });
    expect(await auth.getToken()).toBe(token);
    expect(api.calls[0]?.body).toEqual({ email: "avery@example.com", name: "Avery Chen" });
    expect(localStorage.getItem(FAKE_NEON_SESSION_KEY)).not.toBeNull();
    await auth.signOut();
    expect(await auth.getToken()).toBeNull();
  });

  it("answers rate limits and outages by address", async () => {
    const auth = createFakeNeonAuth();
    if (auth.kind !== "neon") throw new Error("expected a Neon client");
    await expect(auth.sendCode("a+ratelimited@example.com")).rejects.toThrow(/^Too many attempts/);
    await expect(auth.sendCode("a+unreachable@example.com")).rejects.toThrow(/can't be reached/);
  });

  it("the dev adapter mints an unconfirmed token for a +unverified address", async () => {
    const token = jwt({ sub: "dev|u", exp: future() });
    const api = fakeApi({ "POST /api/dev/token": { body: { token } } });
    restore = api.restore;
    const auth = createDevAuth();
    await auth.signInAs({ email: "una+unverified@example.com", name: "Una" });
    await auth.signInAs({ email: "una@example.com", name: "Una" });
    expect(api.calls.map((c) => c.body)).toEqual([
      { email: "una+unverified@example.com", name: "Una", verified: false },
      { email: "una@example.com", name: "Una" },
    ]);
  });

  it("refuses a second code for a +resendfails address", async () => {
    const auth = createFakeNeonAuth();
    if (auth.kind !== "neon") throw new Error("expected a Neon client");
    await auth.sendCode("r+resendfails@example.com");
    await expect(auth.sendCode("R+resendfails@example.com")).rejects.toThrow(/^Too many attempts/);
    await auth.sendCode("other@example.com");
    await auth.sendCode("other@example.com");
  });

  it("fails as many Google clicks as are queued, then lets the next through", async () => {
    localStorage.setItem(FAKE_GOOGLE_FAILS_KEY, "1");
    const auth = createFakeNeonAuth();
    if (auth.kind !== "neon") throw new Error("expected a Neon client");
    await expect(auth.google("/")).rejects.toThrow("Google sign-in couldn't start. Try again.");
    expect(localStorage.getItem(FAKE_GOOGLE_FAILS_KEY)).toBeNull();
  });

  it("asks for an unconfirmed address's token for a +unverified address", async () => {
    const token = jwt({ sub: "dev|u", exp: future() });
    const api = fakeApi({ "POST /api/dev/token": { body: { token } } });
    restore = api.restore;
    const auth = createFakeNeonAuth();
    if (auth.kind !== "neon") throw new Error("expected a Neon client");
    await auth.sendCode("una+unverified@example.com");
    await auth.verifyCode({ email: "una+unverified@example.com", code: FAKE_NEON_CODE, name: "Una" });
    expect(api.calls[0]?.body).toEqual({ email: "una+unverified@example.com", name: "Una", verified: false });
  });
});
