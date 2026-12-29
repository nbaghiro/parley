import { afterEach, describe, expect, it } from "vitest";

import { failure, fakeApi } from "@/test/fakeApi";

import { checkHealth, interpretHealth } from "./client";

describe("interpretHealth", () => {
    it("is up on 200 with status ok", () => {
        expect(
            interpretHealth({ ok: true, status: 200, body: { status: "ok", database: "ok" } }),
        ).toEqual({
            state: "up",
        });
    });

    it("reports an unreachable database from the 503 body", () => {
        expect(
            interpretHealth({
                ok: false,
                status: 503,
                body: { status: "degraded", database: "unreachable" },
            }),
        ).toEqual({ state: "down", reason: "database" });
    });

    it("reads a bodiless proxy error as the API not running", () => {
        expect(interpretHealth({ ok: false, status: 502 })).toEqual({
            state: "down",
            reason: "not_running",
        });
        expect(interpretHealth({ ok: false, status: 504, body: "Bad gateway" })).toEqual({
            state: "down",
            reason: "not_running",
        });
    });

    it("treats anything else as an error", () => {
        expect(interpretHealth({ ok: false, status: 500 })).toEqual({
            state: "down",
            reason: "error",
        });
        expect(interpretHealth({ ok: true, status: 200, body: {} })).toEqual({
            state: "down",
            reason: "error",
        });
    });
});

describe("checkHealth", () => {
    let restore: (() => void) | undefined;
    afterEach(() => {
        restore?.();
        restore = undefined;
    });

    it("treats a network failure as not running", async () => {
        restore = fakeApi({
            "GET /api/health": () => {
                throw new TypeError("Failed to fetch");
            },
        }).restore;
        expect(await checkHealth()).toEqual({ state: "down", reason: "not_running" });
    });

    it("passes the response through interpretHealth", async () => {
        restore = fakeApi({
            "GET /api/health": { body: { status: "ok", database: "ok" } },
        }).restore;
        expect(await checkHealth()).toEqual({ state: "up" });
    });

    it("reads the error body on a 503", async () => {
        restore = fakeApi({
            "GET /api/health": failure(503, { status: "degraded", database: "unreachable" }),
        }).restore;
        expect(await checkHealth()).toEqual({ state: "down", reason: "database" });
    });
});

describe("offlineLine", () => {
    it("explains each state", async () => {
        const { offlineLine } = await import("./client");
        expect(offlineLine({ state: "down", reason: "database" })).toMatch(/Postgres/);
        expect(offlineLine({ state: "down", reason: "not_running" })).toMatch(/make api/);
        expect(offlineLine({ state: "up" })).toMatch(/Reload/);
    });
});
