import { afterEach, describe, expect, it } from "vitest";

import { fixtureRules } from "@/test/cards";
import { AVERY, fakeApi } from "@/test/fakeApi";

import { ApiError, setTokenSource, setUnauthorizedHandler } from "./http";
import {
    getMe,
    getSettings,
    listSearches,
    saveSettings,
    totalNeeds,
    type SearchSummary,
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
            {
                id: "s1",
                title: "Senior Backend Engineer",
                status: "running",
                needs: 7,
                status_line: "Running",
            },
            { id: "s2", title: "Data Engineer", status: "draft", needs: 2, status_line: "Draft" },
        ] satisfies SearchSummary[];
        restore = fakeApi({ "GET /api/searches": { body: rows } }).restore;
        const searches = await listSearches();
        expect(searches).toEqual(rows);
        expect(totalNeeds(searches)).toBe(9);
        expect(totalNeeds([])).toBe(0);
    });

    it("reads and saves the rules", async () => {
        const rules = { ...fixtureRules(), daily_limit: 30 };
        const api = fakeApi({
            "GET /api/settings": { body: rules },
            "PUT /api/settings": { body: rules },
        });
        restore = api.restore;
        await expect(getSettings()).resolves.toEqual(rules);
        await expect(saveSettings(rules)).resolves.toEqual(rules);
        expect(api.calls[1]).toMatchObject({ method: "PUT", path: "/api/settings", body: rules });
    });

    it("sends the session's token as a bearer header", async () => {
        const api = fakeApi({ "GET /api/me": { body: AVERY } });
        restore = api.restore;
        const unsetToken = setTokenSource(() => Promise.resolve("jwt-1"));
        try {
            await getMe();
        } finally {
            unsetToken();
        }
        expect(api.calls[0]?.headers.authorization).toBe("Bearer jwt-1");
    });

    it("sends no Authorization header without a token, and still reports a 401", async () => {
        const api = fakeApi({
            "GET /api/me": {
                status: 401,
                body: { detail: { code: "unauthenticated", message: "Sign in." } },
            },
        });
        restore = api.restore;
        let ended = 0;
        const unset = setUnauthorizedHandler(() => (ended += 1));
        await expect(getMe()).rejects.toBeInstanceOf(ApiError);
        unset();
        expect(api.calls[0]?.headers.authorization).toBeUndefined();
        // The production session is a cookie, so no token doesn't mean no session. The handler
        // decides whether the recruiter was signed in.
        expect(ended).toBe(1);
    });

    it("reports a 401 to a request that carried a token as a session that ended", async () => {
        restore = fakeApi({
            "GET /api/searches": {
                status: 401,
                body: { detail: { code: "unauthenticated", message: "x" } },
            },
        }).restore;
        let ended = 0;
        const unsetToken = setTokenSource(() => Promise.resolve("stale"));
        const unset = setUnauthorizedHandler(() => (ended += 1));
        await expect(listSearches()).rejects.toMatchObject({ status: 401 });
        unset();
        unsetToken();
        expect(ended).toBe(1);
    });

    it("throws ApiError with the API's {code, message} and Retry-After", async () => {
        restore = fakeApi({
            "GET /api/settings": {
                status: 429,
                body: { detail: { code: "too_many_requests", message: "Slow down." } },
                headers: { "Retry-After": "600" },
            },
        }).restore;
        const error = await getSettings().catch((e: unknown) => e);
        expect(error).toBeInstanceOf(ApiError);
        expect(error).toMatchObject({
            status: 429,
            detail: { code: "too_many_requests", message: "Slow down." },
            retryAfter: 600,
        });
    });
});
