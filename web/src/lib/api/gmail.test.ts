import { afterEach, describe, expect, it, vi } from "vitest";

import { must } from "@/test/helpers";

import { setFetcher } from "./http";
import {
    FINISH_FAILED,
    connectGmail,
    consentUrl,
    finishGmail,
    finishLocation,
    gmailLine,
    gmailOutcome,
    startGmail,
    withoutGmailParam,
} from "./gmail";

let restore: (() => void) | undefined;
afterEach(() => {
    restore?.();
});

describe("consentUrl", () => {
    it("follows http and https only", () => {
        expect(
            consentUrl("https://accounts.google.com/o/oauth2/v2/auth?x=1", "http://localhost:8030"),
        ).toBe("https://accounts.google.com/o/oauth2/v2/auth?x=1");
        expect(
            consentUrl("/api/connections/gmail/callback?code=fake", "http://localhost:8030"),
        ).toBe("http://localhost:8030/api/connections/gmail/callback?code=fake");
        expect(consentUrl("javascript:alert(1)", "http://localhost:8030")).toBeNull();
        expect(consentUrl("  ", "http://localhost:8030")).toBeNull();
    });
});

describe("startGmail", () => {
    it("asks for the consent screen with the page to come back to", async () => {
        const seen: string[] = [];
        restore = setFetcher((request) => {
            seen.push(request.url);
            return Promise.resolve(
                new Response(JSON.stringify({ url: "https://accounts.google.com/auth" }), {
                    status: 200,
                }),
            );
        });
        expect(await startGmail("/searches/s1?candidate=c1")).toBe(
            "https://accounts.google.com/auth",
        );
        expect(new URL(must(seen[0])).searchParams.get("return_to")).toBe(
            "/searches/s1?candidate=c1",
        );
    });

    it("never asks to come back to another site", async () => {
        const seen: string[] = [];
        restore = setFetcher((request) => {
            seen.push(request.url);
            return Promise.resolve(
                new Response(JSON.stringify({ url: "https://accounts.google.com/auth" }), {
                    status: 200,
                }),
            );
        });
        await startGmail("//evil.example");
        await startGmail("https://evil.example");
        expect(seen.map((u) => new URL(u).searchParams.get("return_to"))).toEqual([
            "/settings",
            "/settings",
        ]);
    });

    it("fails on an answer without a usable URL, and connectGmail goes to the URL", async () => {
        restore = setFetcher(() =>
            Promise.resolve(
                new Response(JSON.stringify({ url: "data:text/html,hi" }), { status: 200 }),
            ),
        );
        await expect(startGmail("/settings")).rejects.toThrow();
        restore();
        restore = setFetcher(() =>
            Promise.resolve(
                new Response(JSON.stringify({ url: "https://accounts.google.com/auth" }), {
                    status: 200,
                }),
            ),
        );
        const go = vi.fn();
        await connectGmail("/settings", go);
        expect(go).toHaveBeenCalledWith("https://accounts.google.com/auth");
    });
});

describe("finishGmail", () => {
    it("posts what Google sent back and answers where to go, once per state", async () => {
        const seen: { url: string; body: unknown; type: string | null }[] = [];
        restore = setFetcher(async (request) => {
            seen.push({
                url: request.url,
                body: await request.json(),
                type: request.headers.get("Content-Type"),
            });
            return new Response(
                JSON.stringify({
                    outcome: "connected",
                    reason: null,
                    location: "/settings?gmail=connected",
                }),
                { status: 200 },
            );
        });
        const search = new URLSearchParams("code=c-1&state=s-1&scope=x");
        const [a, b] = await Promise.all([
            finishGmail(search),
            finishGmail(new URLSearchParams(search)),
        ]);
        expect([a, b]).toEqual(["/settings?gmail=connected", "/settings?gmail=connected"]);
        expect(seen).toHaveLength(1);
        expect(new URL(must(seen[0]).url).pathname).toBe("/api/connections/gmail/callback");
        expect(must(seen[0]).body).toEqual({ state: "s-1", code: "c-1", error: "" });
    });

    it("goes to Settings with a failure when the API can't be reached", async () => {
        restore = setFetcher(() => {
            throw new TypeError("offline");
        });
        expect(await finishGmail(new URLSearchParams("code=c-2&state=s-2"))).toBe(FINISH_FAILED);
    });

    it("only follows a same-site path", () => {
        expect(finishLocation("/searches/s1?gmail=connected")).toBe("/searches/s1?gmail=connected");
        expect(finishLocation("//evil.example")).toBe(FINISH_FAILED);
        expect(finishLocation("https://evil.example")).toBe(FINISH_FAILED);
        expect(finishLocation("/\\evil.example")).toBe(FINISH_FAILED);
    });
});

describe("gmailOutcome", () => {
    it("reads what the callback said", () => {
        expect(gmailOutcome(new URLSearchParams("gmail=connected"))?.tone).toBe("good");
        expect(gmailOutcome(new URLSearchParams("gmail=denied"))?.text).toMatch(
            /access wasn't granted/,
        );
        expect(gmailOutcome(new URLSearchParams("gmail=failed"))?.text).toBe(
            "Gmail couldn't be connected. Try again in a minute.",
        );
        expect(gmailOutcome(new URLSearchParams(""))).toBeNull();
    });

    it("says why when the callback gives a reason", () => {
        expect(gmailOutcome(new URLSearchParams("gmail=denied&reason=scope"))?.text).toBe(
            "Gmail wasn't connected because a permission was left unticked. Try again and allow both permissions.",
        );
        expect(gmailOutcome(new URLSearchParams("gmail=failed&reason=expired"))?.text).toBe(
            "Gmail wasn't connected because the link from Google expired. Connect it again.",
        );
        expect(gmailOutcome(new URLSearchParams("gmail=failed&reason=state"))?.text).toBe(
            "Gmail couldn't be connected. Try again in a minute.",
        );
        expect(gmailOutcome(new URLSearchParams("gmail=failed&reason=account"))?.text).toMatch(
            /started from a different Parley account/,
        );
        expect(gmailOutcome(new URLSearchParams("gmail=failed&reason=used"))?.text).toMatch(
            /already used/,
        );
    });

    it("drops the param and keeps the rest", () => {
        expect(withoutGmailParam("/settings?gmail=connected")).toBe("/settings");
        expect(withoutGmailParam("/searches/s1?gmail=denied&reason=x&candidate=c1")).toBe(
            "/searches/s1?candidate=c1",
        );
    });
});

describe("gmailLine", () => {
    it("says whether Gmail is connected and as whom", () => {
        expect(gmailLine(undefined)).toEqual({ text: "Not connected", tone: "neutral" });
        expect(gmailLine({ status: "ok", handle: "sam@example.com" })).toEqual({
            text: "Connected as sam@example.com",
            tone: "good",
        });
        // The summary that comes with the session has no handle yet.
        expect(gmailLine({ status: "ok" }).text).toBe("Connected");
        expect(gmailLine({ status: "failed", handle: "sam@example.com" }).tone).toBe("bad");
    });
});
