import { afterEach, describe, expect, it } from "vitest";

import { defaultRules } from "@/lib/rules";
import { AVERY, fakeApi } from "@/test/fakeApi";

import { ApiError } from "./http";
import {
  getMe,
  getSettings,
  listSearches,
  logout,
  resendVerification,
  saveSettings,
  signup,
  totalNeeds,
  verifyEmail,
} from "./endpoints";

let restore: (() => void) | undefined;
afterEach(() => restore?.());

describe("endpoints", () => {
  it("returns /api/me as the API sends it", async () => {
    restore = fakeApi({ "GET /api/me": { body: AVERY } }).restore;
    await expect(getMe()).resolves.toEqual(AVERY);
  });

  it("returns the search list and sums the needs", async () => {
    const rows = [
      { id: "s1", title: "Senior Backend Engineer", status: "live", needs: 7 },
      { id: "s2", title: "Data Engineer", status: "draft", needs: 2 },
    ];
    restore = fakeApi({ "GET /api/searches": { body: rows } }).restore;
    const searches = await listSearches();
    expect(searches).toEqual(rows);
    expect(totalNeeds(searches)).toBe(9);
    expect(totalNeeds([])).toBe(0);
  });

  it("returns the sign-up result, including whether the email went out", async () => {
    const api = fakeApi({ "POST /api/signup": { status: 201, body: { email: "a@x.co", email_sent: false } } });
    restore = api.restore;
    await expect(signup({ email: "a@x.co", name: "A", password: "long enough" })).resolves.toEqual({
      email: "a@x.co",
      email_sent: false,
    });
    expect(api.calls).toEqual([
      { method: "POST", path: "/api/signup", body: { email: "a@x.co", name: "A", password: "long enough" } },
    ]);
  });

  it("posts a token and password to verify and an email to resend", async () => {
    const api = fakeApi({
      "POST /api/verify": (body) =>
        body && typeof body === "object" && "token" in body ? { body: AVERY } : { status: 202, body: { status: "sent" } },
    });
    restore = api.restore;
    await expect(verifyEmail("t1", "correct horse")).resolves.toEqual(AVERY);
    await expect(resendVerification("a@x.co")).resolves.toBeUndefined();
    expect(api.calls.map((c) => c.body)).toEqual([{ token: "t1", password: "correct horse" }, { email: "a@x.co" }]);
  });

  it("reads and saves the rules", async () => {
    const rules = { ...defaultRules("Avery", "America/Toronto"), daily_limit: 30 };
    const api = fakeApi({
      "GET /api/settings": { body: rules },
      "PUT /api/settings": (body) => ({ body }),
    });
    restore = api.restore;
    await expect(getSettings()).resolves.toEqual(rules);
    await expect(saveSettings(rules)).resolves.toEqual(rules);
    expect(api.calls[1]).toEqual({ method: "PUT", path: "/api/settings", body: rules });
  });

  it("accepts a 204 with no body", async () => {
    restore = fakeApi({ "POST /api/logout": { status: 204 } }).restore;
    await expect(logout()).resolves.toBeUndefined();
  });

  it("throws ApiError with the API's {code, message} and Retry-After", async () => {
    restore = fakeApi({
      "POST /api/verify": {
        status: 429,
        body: { detail: { code: "too_many_requests", message: "Slow down." } },
        headers: { "Retry-After": "600" },
      },
    }).restore;
    const error = await resendVerification("a@x.co").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 429,
      detail: { code: "too_many_requests", message: "Slow down." },
      retryAfter: 600,
    });
  });
});
