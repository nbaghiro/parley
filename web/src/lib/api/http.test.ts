import { afterEach, describe, expect, it } from "vitest";

import {
    ApiError,
    describeError,
    errorCode,
    isAuthUnavailable,
    isUnauthorized,
    isUnreachable,
    send,
    setFetcher,
    unwrap,
} from "./http";

let restore: (() => void) | undefined;
afterEach(() => restore?.());

describe("unwrap", () => {
    it("returns the data of a successful call", async () => {
        const response = new Response(null, { status: 200 });
        await expect(unwrap(Promise.resolve({ data: { ok: true }, response }))).resolves.toEqual({
            ok: true,
        });
    });

    it("keeps a non-JSON error body as the detail", async () => {
        const response = new Response(null, { status: 502 });
        await expect(
            unwrap(Promise.resolve({ error: "Bad gateway", response })),
        ).rejects.toMatchObject({
            status: 502,
            detail: "Bad gateway",
        });
    });

    it("turns a network failure into status 0", async () => {
        await expect(
            unwrap(Promise.reject(new TypeError("Failed to fetch"))),
        ).rejects.toMatchObject({ status: 0 });
    });

    it("sends requests through the swappable fetcher", async () => {
        let seen: Request | undefined;
        restore = setFetcher((request) => {
            seen = request;
            return Promise.resolve(new Response("{}", { status: 200 }));
        });
        await send(new Request("http://parley.test/api/me"));
        expect(seen?.url).toBe("http://parley.test/api/me");
    });
});

describe("describeError", () => {
    it("reads the API's {code, message} detail", () => {
        const err = (status: number, code: string, message: string, retry?: number) =>
            new ApiError(status, { code, message }, retry);
        expect(describeError(err(403, "email_not_verified", "x"))).toMatch(/^Confirm your email/);
        expect(describeError(err(401, "unauthenticated", "x"))).toBe(
            "Your session has ended. Sign in again.",
        );
        expect(describeError(err(429, "too_many_requests", "x", 30))).toBe(
            "Too many attempts. Wait a minute, then try again.",
        );
        expect(describeError(err(429, "locked", "x", 600))).toBe(
            "Too many attempts. Wait 10 minutes, then try again.",
        );
        expect(describeError(err(404, "not_found", "That search couldn't be found"))).toBe(
            "That search couldn't be found.",
        );
        expect(errorCode(err(403, "email_not_verified", "x"))).toBe("email_not_verified");
        expect(errorCode(new ApiError(502, "Bad gateway"))).toBeUndefined();
    });

    it("says how long to wait on a lockout", () => {
        const locked = (retry?: number) =>
            new ApiError(429, { code: "locked", message: "x" }, retry);
        expect(describeError(locked(900))).toBe(
            "Too many attempts. Wait 15 minutes, then try again.",
        );
        expect(describeError(locked(30))).toBe("Too many attempts. Wait a minute, then try again.");
        expect(describeError(new ApiError(429, undefined))).toBe(
            "Too many attempts. Wait a few minutes, then try again.",
        );
        expect(describeError(locked(60))).toBe("Too many attempts. Wait 1 minute, then try again.");
    });

    it("reads the first validation message on 422", () => {
        const detail = [
            {
                loc: ["body", "password"],
                msg: "Value error, Use at least 8 characters",
                type: "value_error",
            },
        ];
        expect(describeError(new ApiError(422, detail))).toBe("Use at least 8 characters.");
        expect(describeError(new ApiError(422, []))).toBe(
            "Check the highlighted fields and try again.",
        );
    });

    it("shows the API's message for codes it doesn't map, and the fallback without one", () => {
        expect(
            describeError(
                new ApiError(400, {
                    code: "blocked",
                    message: "That address is on your block list",
                }),
            ),
        ).toBe("That address is on your block list.");
        expect(describeError(new ApiError(400, "weird_code"), "Fallback.")).toBe("Fallback.");
        expect(describeError(new ApiError(500, "Internal Server Error"), "Fallback.")).toBe(
            "Fallback.",
        );
    });

    it("says the server can't be reached for network and proxy failures", () => {
        for (const status of [0, 502, 503, 504]) {
            expect(describeError(new ApiError(status, undefined))).toMatch(/can't be reached/);
        }
    });

    it("reads the API's code on a 503 before calling the server unreachable", () => {
        const auth = new ApiError(503, {
            code: "auth_unavailable",
            message: "Sign-in is unavailable right now. Please try again shortly.",
        });
        expect(describeError(auth)).toBe(
            "Sign-in is unavailable right now. Try again in a minute.",
        );
        const database = new ApiError(503, { code: "database_unavailable", message: "x" });
        expect(describeError(database)).toBe(
            "Parley can't reach its database right now. Try again in a minute.",
        );
    });

    it("uses the fallback for anything that isn't an ApiError", () => {
        expect(describeError(new Error("boom"), "Try again.")).toBe("Try again.");
    });

    it("classifies errors", () => {
        expect(isUnauthorized(new ApiError(401, undefined))).toBe(true);
        expect(isUnauthorized(new ApiError(403, undefined))).toBe(false);
        expect(isUnreachable(new ApiError(0, "network"))).toBe(true);
        // A 500 from /api/me is the API failing, not the recruiter being signed out.
        expect(isUnreachable(new ApiError(500, undefined))).toBe(true);
        expect(
            isUnreachable(new ApiError(503, { code: "database_unavailable", message: "x" })),
        ).toBe(true);
        expect(isUnreachable(new ApiError(404, undefined))).toBe(false);
        const auth = new ApiError(503, { code: "auth_unavailable", message: "x" });
        expect(isUnreachable(auth)).toBe(false);
        expect(isAuthUnavailable(auth)).toBe(true);
        expect(isAuthUnavailable(new ApiError(503, undefined))).toBe(false);
    });
});
