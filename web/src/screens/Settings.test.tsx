import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { App } from "@/App";
import type { Schema } from "@/lib/api/client";
import { resetSearches } from "@/lib/searches";
import { resetThemeStore } from "@/ui/theme";
import { AVERY, fakeApi, routes, type FakeTable } from "@/test/fakeApi";
import { fakeDevAuth } from "@/test/fakeAuth";
import { must } from "@/test/helpers";

let restore: (() => void) | undefined;
let undo: (() => void) | undefined;

const GMAIL: Schema<"ConnectionOut"> = {
    provider: "gmail",
    status: "ok",
    handle: "avery@northwind.example",
    failure: null,
    checked_at: null,
    created_at: "2026-11-20T10:00:00Z",
    other_mailboxes: [],
};

function start(extra: FakeTable = routes({}), resetUrl = true) {
    const api = fakeApi(
        {
            "GET /api/me": { body: AVERY },
            "GET /api/searches": { body: [] },
            "GET /api/settings": { body: AVERY.rules },
            "GET /api/connections": { body: [] },
            "GET /api/never-contact": { body: [] },
        },
        extra,
    );
    restore = api.restore;
    const auth = fakeDevAuth({ signedIn: true });
    undo = auth.restore;
    if (resetUrl) window.history.replaceState(null, "", "/settings");
    render(<App />);
    return auth;
}

beforeEach(() => {
    resetSearches();
    resetThemeStore();
    localStorage.clear();
});

afterEach(() => {
    cleanup();
    restore?.();
    undo?.();
    window.history.replaceState(null, "", "/");
});

describe("Settings", () => {
    it("keeps the account and says why when deleting fails, and Cancel closes the form", async () => {
        start(
            routes({
                "DELETE /api/me": {
                    status: 503,
                    body: { detail: { code: "database_unavailable", message: "x" } },
                },
            }),
        );
        await screen.findByRole("heading", { name: "Settings" });
        fireEvent.click(screen.getByRole("button", { name: "Delete account" }));
        fireEvent.change(screen.getByLabelText(`Type ${AVERY.user.email} to confirm`), {
            target: { value: AVERY.user.email },
        });
        fireEvent.click(screen.getByRole("button", { name: "Delete my account" }));
        expect((await screen.findByRole("alert")).textContent).toBe(
            "Parley can't reach its database right now. Try again in a minute.",
        );
        expect(window.location.pathname).toBe("/settings");
        fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
        expect(screen.queryByRole("button", { name: "Delete my account" })).toBeNull();
        expect(screen.getByRole("button", { name: "Delete account" })).toBeTruthy();
    });

    it("sends the recruiter to sign in when deleting fails because the session had expired", async () => {
        start(
            routes({
                "DELETE /api/me": {
                    status: 401,
                    body: { detail: { code: "unauthenticated", message: "Sign in again." } },
                },
            }),
        );
        await screen.findByRole("heading", { name: "Settings" });
        fireEvent.click(screen.getByRole("button", { name: "Delete account" }));
        fireEvent.change(screen.getByLabelText(`Type ${AVERY.user.email} to confirm`), {
            target: { value: AVERY.user.email },
        });
        fireEvent.click(screen.getByRole("button", { name: "Delete my account" }));
        await waitFor(() => {
            expect(window.location.pathname).toBe("/signin");
        });
        expect(window.location.search).toBe(`?next=${encodeURIComponent("/settings")}`);
    });

    it("says when connections can't be loaded, and asks for no provider keys", async () => {
        start(routes({ "GET /api/connections": { status: 500, body: { detail: "boom" } } }));
        // The Gmail card offers Try again.
        expect((await screen.findAllByText(/Try again/)).length).toBe(1);
        expect(screen.queryByRole("region", { name: "People Data Labs" })).toBeNull();
        expect(screen.queryByText(/API key/)).toBeNull();
    });

    it("a status read that was already on its way doesn't bring Gmail back after a disconnect", async () => {
        let release: (() => void) | undefined;
        const held = new Promise<void>((resolve) => (release = resolve));
        start(
            routes({
                // The read is still on its way when the recruiter disconnects (the card shows what the
                // session said meanwhile), and answers with the old connection after the disconnect.
                "GET /api/connections": async () => {
                    await held;
                    return { body: [{ ...GMAIL, status: "ok" }] };
                },
                "DELETE /api/connections/gmail": () => ({ status: 204 }),
                "GET /api/me": {
                    body: { ...AVERY, connections: [{ provider: "gmail", status: "ok" }] },
                },
            }),
        );
        const gmail = await screen.findByRole("region", { name: "Gmail" });
        expect(within(gmail).getByTestId("gmail-status").textContent).toBe("Connected");
        fireEvent.click(within(gmail).getByRole("button", { name: "Disconnect" }));
        fireEvent.click(within(gmail).getByRole("button", { name: "Disconnect" }));
        await within(gmail).findByText(
            "Gmail is disconnected. Approved emails wait until you connect it again.",
        );
        must(release)();
        await waitFor(() => {
            expect(gmail.getAttribute("aria-busy")).toBeNull();
        });
        expect(within(gmail).getByTestId("gmail-status").textContent).toBe("Not connected");
    });

    it("asks to reconnect a Gmail that stopped working, and says when access was refused", async () => {
        window.history.replaceState(null, "", "/settings?gmail=denied");
        start(
            routes({ "GET /api/connections": { body: [{ ...GMAIL, status: "failed" }] } }),
            false,
        );
        const gmail = await screen.findByRole("region", { name: "Gmail" });
        expect(within(gmail).getByRole("alert").textContent).toMatch(/access wasn't granted/);
        await waitFor(() => {
            expect(within(gmail).getByRole("button", { name: "Reconnect Gmail" })).toBeTruthy();
        });
        expect(gmail.getAttribute("data-need")).toBe("true");
    });

    it("names the mailbox Parley sent from before a reconnect as someone else", async () => {
        start(
            routes({
                "GET /api/connections": {
                    body: [{ ...GMAIL, other_mailboxes: ["avery@oldco.example"] }],
                },
            }),
        );
        const note = await screen.findByTestId("gmail-other-mailboxes");
        expect(note.textContent).toMatch(
            /emails sent from avery@oldco\.example arrive in that mailbox, which Parley can't read while avery@northwind\.example is connected/,
        );
    });
});
