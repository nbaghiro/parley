import { afterEach, describe, expect, it, vi } from "vitest";

import type { Schema } from "@/lib/api/client";
import { setFetcher } from "@/lib/api/http";
import { failure, fakeApi, type FakeReply } from "@/test/fakeApi";

import { createNeonAuth, describeAuthError } from "./neon";
import { AuthFailure } from "./types";

let restore: (() => void) | undefined;
afterEach(() => {
    restore?.();
    restore = undefined;
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
});

function inZone(timeZone: string): void {
    const real = new Intl.DateTimeFormat().resolvedOptions();
    vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockReturnValue({
        ...real,
        timeZone,
    });
}

function refused(
    status: 400 | 401 | 422 | 429 | 503,
    code: string,
    message = "x",
    headers: Record<string, string> = {},
) {
    return failure(status, { detail: { code, message } }, headers);
}

async function failureOf(run: Promise<unknown>): Promise<AuthFailure> {
    try {
        await run;
    } catch (error) {
        if (error instanceof AuthFailure) return error;
        throw error;
    }
    throw new Error("expected the call to fail");
}

describe("the sign-in client", () => {
    it("signs up, then confirms the address with the code", async () => {
        const api = fakeApi({
            "POST /api/auth/sign-up": { body: { next: "code" } },
            "POST /api/auth/verify": {
                body: { next: "signed-in", user: { email: "a@b.co", name: "A" } },
            },
        });
        restore = api.restore;
        const auth = createNeonAuth();
        await expect(
            auth.signUp({ name: "Avery", email: "a@b.co", password: "long enough" }),
        ).resolves.toBe("code");
        await auth.verifyEmail({ email: "a@b.co", code: "000000" });
        expect(api.calls.map((c) => [c.method, c.path, c.body])).toEqual([
            [
                "POST",
                "/api/auth/sign-up",
                { name: "Avery", email: "a@b.co", password: "long enough" },
            ],
            ["POST", "/api/auth/verify", { email: "a@b.co", code: "000000" }],
        ]);
        // No bearer: the session is the cookie.
        expect(api.calls.every((c) => !("authorization" in c.headers))).toBe(true);
    });

    it("passes on what sign-in and reset lead to", async () => {
        let next: Schema<"SignedIn">["next"] = "signed-in";
        restore = fakeApi({
            "POST /api/auth/sign-in": () => ({ body: { next } }),
            "POST /api/auth/reset": (body) =>
                body.code ? { body: { next } } : { status: 202, body: { next: "code" } },
        }).restore;
        const auth = createNeonAuth();
        await expect(auth.signIn({ email: "a@b.co", password: "pw" })).resolves.toBe("signed-in");
        next = "verify";
        await expect(auth.signIn({ email: "a@b.co", password: "pw" })).resolves.toBe("verify");
        await expect(auth.requestReset("a@b.co")).resolves.toBeUndefined();
        await expect(
            auth.resetPassword({ email: "a@b.co", code: "000000", password: "new password" }),
        ).resolves.toBe("verify");
    });

    it("turns the API's refusals into the form's lines, keeping the code", async () => {
        restore = fakeApi({
            "POST /api/auth/sign-in": refused(401, "wrong_password"),
            "POST /api/auth/code/sign-in": refused(400, "code_expired"),
            "POST /api/auth/verify": refused(400, "too_many_attempts"),
            "POST /api/auth/code": refused(429, "rate_limited", "x", { "Retry-After": "60" }),
            "POST /api/auth/sign-up": refused(503, "auth_unavailable"),
            "POST /api/auth/reset": refused(422, "weak_password"),
        }).restore;
        const auth = createNeonAuth();
        const wrong = await failureOf(auth.signIn({ email: "a@b.co", password: "nope" }));
        expect([wrong.message, wrong.code]).toEqual([
            "That email and password don't match.",
            "wrong_password",
        ]);
        expect(
            (await failureOf(auth.signInWithCode({ email: "a@b.co", code: "111111" }))).message,
        ).toBe("That code has expired. Send a new one.");
        expect(
            (await failureOf(auth.verifyEmail({ email: "a@b.co", code: "111111" }))).message,
        ).toBe("Too many wrong codes. Send a new one and try again.");
        expect((await failureOf(auth.sendCode("a@b.co"))).message).toBe(
            "Too many attempts. Wait a few minutes, then try again.",
        );
        expect(
            (await failureOf(auth.signUp({ name: "A", email: "a@b.co", password: "long enough" })))
                .message,
        ).toBe("Sign-in is unavailable right now. Try again in a minute.");
        expect(
            (
                await failureOf(
                    auth.resetPassword({
                        email: "a@b.co",
                        code: "000000",
                        password: "x".repeat(8),
                    }),
                )
            ).message,
        ).toBe("That password isn't accepted. Please choose a different one.");
    });

    it("explains a field the API rejected, and a server it can't reach", async () => {
        restore = fakeApi({
            "POST /api/auth/code": {
                status: 422,
                body: { detail: [{ msg: "Value error, Enter a valid email address" }] },
            },
        }).restore;
        const auth = createNeonAuth();
        expect((await failureOf(auth.sendCode("a@b"))).message).toBe(
            "Enter a valid email address.",
        );
        restore();
        restore = setFetcher(() => Promise.reject(new TypeError("Failed to fetch")));
        const down = await failureOf(auth.signIn({ email: "a@b.co", password: "pw" }));
        expect([down.message, down.code]).toEqual([
            "Parley's server can't be reached. Check your connection and try again.",
            "network",
        ]);
    });

    it("reads the session from the API, and throws when it can't say", async () => {
        let reply: FakeReply<"GET /api/auth/session"> = {
            body: { user: { email: "a@b.co", name: "A" }, expired: false },
        };
        restore = fakeApi({ "GET /api/auth/session": () => reply }).restore;
        const auth = createNeonAuth();
        await expect(auth.hasSession()).resolves.toBe(true);
        await expect(auth.getToken()).resolves.toBeNull();
        reply = { body: { user: null, expired: true } };
        await expect(auth.hasSession()).resolves.toBe(false);
        reply = refused(503, "auth_unavailable");
        await expect(auth.hasSession()).rejects.toMatchObject({ status: 503 });
    });

    it("signs out even when the server can't be reached", async () => {
        const api = fakeApi({ "POST /api/auth/sign-out": { status: 204 } });
        restore = api.restore;
        await createNeonAuth().signOut();
        expect(api.calls.map((c) => c.path)).toEqual(["/api/auth/sign-out"]);
        restore();
        restore = setFetcher(() => Promise.reject(new TypeError("Failed to fetch")));
        await expect(createNeonAuth().signOut()).resolves.toBeUndefined();
    });

    it("sends the browser to the API's Google route with the page and origin to come back to", async () => {
        inZone("Asia/Tokyo");
        const assign = vi.fn();
        vi.stubGlobal("location", { assign, origin: "https://parley-web-x.onrender.com" });
        await createNeonAuth().google("/settings?tab=1");
        expect(assign).toHaveBeenCalledWith(
            "/api/auth/google?return=%2Fsettings%3Ftab%3D1&origin=https%3A%2F%2Fparley-web-x.onrender.com",
        );
    });

    it("names the browser's time zone for a new account when Parley offers it", async () => {
        inZone("America/Vancouver");
        const api = fakeApi({ "POST /api/auth/sign-in": { body: { next: "verify" } } });
        restore = api.restore;
        await createNeonAuth().signIn({ email: "a@b.co", password: "long enough" });
        expect(api.calls[0]?.headers["x-time-zone"]).toBe("America/Vancouver");
        const assign = vi.fn();
        vi.stubGlobal("location", { assign, origin: "https://parley.example" });
        await createNeonAuth().google("/today");
        expect(assign).toHaveBeenCalledWith(
            "/api/auth/google?return=%2Ftoday&origin=https%3A%2F%2Fparley.example&zone=America%2FVancouver",
        );
    });

    it("leaves the zone out when Ground rules doesn't offer it, so the account starts on the default", async () => {
        inZone("Asia/Tokyo");
        const api = fakeApi({ "POST /api/auth/sign-in": { body: { next: "verify" } } });
        restore = api.restore;
        await createNeonAuth().signIn({ email: "a@b.co", password: "long enough" });
        expect(api.calls[0]?.headers).not.toHaveProperty("x-time-zone");
    });
});

describe("describeAuthError", () => {
    it("keeps an AuthFailure's own line and falls back for anything unknown", () => {
        expect(describeAuthError(new AuthFailure("Already said."), "fallback")).toBe(
            "Already said.",
        );
        expect(describeAuthError(new Error("boom"), "Try again.")).toBe("Try again.");
    });
});
