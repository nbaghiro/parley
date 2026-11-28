import { beforeEach, describe, expect, it, vi } from "vitest";

import { AuthFailure } from "./types";

/* The real adapter over a mocked SDK client. The e2e specs in e2e/neon-sdk/ run the real SDK
   against Neon-shaped HTTP answers; this pins the calls the adapter makes and how it reads what
   the SDK returns or throws. */

const client = {
  getSession: vi.fn(),
  signOut: vi.fn(),
  emailOtp: { sendVerificationOtp: vi.fn() },
  signIn: { emailOtp: vi.fn(), social: vi.fn() },
};
const createAuthClient = vi.fn((url: string) => {
  void url;
  return client;
});

vi.mock("@neondatabase/neon-js/auth", () => ({ createAuthClient: (url: string) => createAuthClient(url) }));

const { createNeonAuth, jwtFrom, refusalFrom } = await import("./neon");

function jwt(claims: Record<string, unknown>): string {
  const part = (value: unknown) => btoa(JSON.stringify(value)).replace(/=+$/, "").replace(/\+/g, "-").replace(/\//g, "_");
  return `${part({ alg: "EdDSA" })}.${part(claims)}.c2ln`;
}

/** What the SDK (0.9.0-beta) throws for a non-2xx answer: an AuthApiError with these fields. */
function thrown(status: number, message: string, code: string): Error {
  return Object.assign(new Error(message), { name: "AuthApiError", status, code });
}

const ok = <T,>(data: T) => Promise.resolve({ data, error: null });

beforeEach(() => {
  for (const fn of [client.getSession, client.signOut, client.emailOtp.sendVerificationOtp, client.signIn.emailOtp, client.signIn.social]) {
    fn.mockReset();
  }
  createAuthClient.mockClear();
});

describe("the Neon adapter's calls", () => {
  it("builds the client from the auth URL", () => {
    createNeonAuth("https://auth.example.test/neondb/auth");
    expect(createAuthClient).toHaveBeenCalledWith("https://auth.example.test/neondb/auth");
  });

  it("asks for a sign-in code", async () => {
    client.emailOtp.sendVerificationOtp.mockReturnValue(ok({ success: true }));
    await createNeonAuth("u").sendCode("avery@example.com");
    expect(client.emailOtp.sendVerificationOtp).toHaveBeenCalledWith({ email: "avery@example.com", type: "sign-in" });
  });

  it("signs in with the code, sending a name only when there is one", async () => {
    client.signIn.emailOtp.mockReturnValue(ok({ token: "opaque", user: {} }));
    const auth = createNeonAuth("u");
    await auth.verifyCode({ email: "a@example.com", code: "424242", name: "Avery Chen" });
    await auth.verifyCode({ email: "a@example.com", code: "424242" });
    expect(client.signIn.emailOtp.mock.calls).toEqual([
      [{ email: "a@example.com", otp: "424242", name: "Avery Chen" }],
      [{ email: "a@example.com", otp: "424242" }],
    ]);
  });

  it("starts Google with an absolute callback on this site", async () => {
    client.signIn.social.mockReturnValue(ok({ url: "https://accounts.google.com/", redirect: true }));
    await createNeonAuth("u").google("/settings");
    expect(client.signIn.social).toHaveBeenCalledWith({ provider: "google", callbackURL: `${window.location.origin}/settings` });
  });

  it("reads the JWT from the session, reuses it while fresh, and forgets it on sign-out", async () => {
    const token = jwt({ sub: "u1", exp: Math.floor(Date.now() / 1000) + 900 });
    client.getSession.mockReturnValue(ok({ session: { token }, user: {} }));
    client.signOut.mockReturnValue(ok({ success: true }));
    const auth = createNeonAuth("u");
    expect(await auth.getToken()).toBe(token);
    expect(await auth.getToken()).toBe(token);
    expect(client.getSession).toHaveBeenCalledTimes(1);
    await auth.signOut();
    expect(client.signOut).toHaveBeenCalledTimes(1);
    client.getSession.mockReturnValue(ok(null));
    expect(await auth.getToken()).toBeNull();
  });

  it("never hands the API Better Auth's opaque session token", async () => {
    client.getSession.mockReturnValue(ok({ session: { token: "opaque-session-token" }, user: {} }));
    expect(await createNeonAuth("u").getToken()).toBeNull();
  });

  it("signs out locally even when Neon can't be reached", async () => {
    client.signOut.mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(createNeonAuth("u").signOut()).resolves.toBeUndefined();
  });
});

describe("the Neon adapter's errors", () => {
  it("reads a thrown refusal as Neon's reason, not an outage", async () => {
    const auth = createNeonAuth("u");
    client.signIn.emailOtp.mockRejectedValue(thrown(400, "Invalid OTP", "validation_failed"));
    await expect(auth.verifyCode({ email: "a@example.com", code: "111111" })).rejects.toThrow(/^That code isn't right/);
    client.signIn.emailOtp.mockRejectedValue(thrown(400, "OTP expired", "validation_failed"));
    await expect(auth.verifyCode({ email: "a@example.com", code: "000000" })).rejects.toThrow("That code has expired. Send a new one.");
    client.signIn.emailOtp.mockRejectedValue(thrown(403, "Too many attempts", "feature_not_supported"));
    await expect(auth.verifyCode({ email: "a@example.com", code: "1" })).rejects.toThrow(/^Too many wrong codes/);
    client.emailOtp.sendVerificationOtp.mockRejectedValue(thrown(429, "Too many requests. Please try again later.", "over_request_rate_limit"));
    await expect(auth.sendCode("a@example.com")).rejects.toThrow(/^Too many attempts\. Wait a minute/);
    client.emailOtp.sendVerificationOtp.mockRejectedValue(thrown(400, "Invalid email address", "email_address_invalid"));
    await expect(auth.sendCode("nope")).rejects.toThrow(/^Enter a valid email address/);
  });

  it("falls back to the call's own line for a refusal it doesn't know", async () => {
    client.emailOtp.sendVerificationOtp.mockRejectedValue(thrown(500, "boom", "unexpected_failure"));
    await expect(createNeonAuth("u").sendCode("a@example.com")).rejects.toThrow("The code couldn't be sent. Try again.");
  });

  it("calls a failure with no answer unreachable", async () => {
    client.emailOtp.sendVerificationOtp.mockRejectedValue(new TypeError("Failed to fetch"));
    const failure = await createNeonAuth("u").sendCode("a@example.com").catch((e: unknown) => e);
    expect(failure).toBeInstanceOf(AuthFailure);
    expect((failure as AuthFailure).code).toBe("network");
    expect((failure as AuthFailure).message).toMatch(/can't be reached/);
  });

  it("still reads an error returned as { error }", async () => {
    client.signIn.emailOtp.mockReturnValue(Promise.resolve({ data: null, error: { code: "INVALID_OTP", status: 400 } }));
    await expect(createNeonAuth("u").verifyCode({ email: "a@example.com", code: "1" })).rejects.toThrow(/^That code isn't right/);
  });

  it("pulls status, message and code out of what the SDK throws", () => {
    expect(refusalFrom(thrown(400, "Invalid OTP", "validation_failed"))).toEqual({ status: 400, message: "Invalid OTP", code: "INVALID_OTP" });
    expect(refusalFrom(new TypeError("Failed to fetch"))).toBeNull();
    expect(refusalFrom(null)).toBeNull();
    expect(jwtFrom({ token: "a.b" })).toBeNull();
    expect(jwtFrom(null)).toBeNull();
  });
});
