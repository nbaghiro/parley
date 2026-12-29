import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { App } from "@/App";
import { resetSearches } from "@/lib/searches";
import { AVERY, fakeApi, type FakeCall, type FakeReply } from "@/test/fakeApi";
import { fakeDevAuth } from "@/test/fakeAuth";
import { resetThemeStore } from "@/ui/theme";
import { must } from "@/test/must";

let restore: (() => void) | undefined;
let undo: (() => void) | undefined;
let calls: FakeCall[] = [];

beforeEach(() => {
    resetSearches();
    resetThemeStore();
});

afterEach(() => {
    cleanup();
    restore?.();
    undo?.();
    window.history.replaceState(null, "", "/");
});

function start(answer: FakeReply<"POST /api/connections/gmail/callback">) {
    const api = fakeApi({
        "GET /api/me": { body: AVERY },
        "GET /api/searches": { body: [] },
        "GET /api/settings": { body: AVERY.rules },
        "GET /api/connections": {
            body: [
                {
                    provider: "gmail",
                    status: "ok",
                    handle: "avery@northwind.example",
                    failure: null,
                    checked_at: null,
                    created_at: "2026-11-27T10:00:00Z",
                },
            ],
        },
        "GET /api/never-contact": { body: [] },
        "POST /api/connections/gmail/callback": answer,
    });
    restore = api.restore;
    calls = api.calls;
    undo = fakeDevAuth({ signedIn: true }).restore;
    render(<App />);
}

describe("GmailCallback", () => {
    it("hands Google's answer to the API with the sign-in and goes where it says", async () => {
        window.history.replaceState(null, "", "/connect/gmail?code=c-ok&state=s-ok&scope=x");
        start({
            body: { outcome: "connected", reason: null, location: "/settings?gmail=connected" },
        });
        expect((await screen.findByRole("status")).textContent).toBe("Connecting Gmail");
        const gmail = await screen.findByRole("region", { name: "Gmail" });
        expect(within(gmail).getByRole("status").textContent).toMatch(/^Gmail is connected\./);
        await waitFor(() => {
            expect(window.location.pathname + window.location.search).toBe("/settings");
        });
        const posted = calls.filter((c) => c.method === "POST");
        expect(posted).toHaveLength(1);
        expect(must(posted[0]).body).toEqual({ state: "s-ok", code: "c-ok", error: "" });
    });

    it("says it failed when the API refuses it", async () => {
        window.history.replaceState(null, "", "/connect/gmail?code=c-bad&state=s-bad");
        start({ status: 500, body: {} });
        const gmail = await screen.findByRole("region", { name: "Gmail" });
        expect(within(gmail).getByRole("alert").textContent).toBe(
            "Gmail couldn't be connected. Try again in a minute.",
        );
    });
});
