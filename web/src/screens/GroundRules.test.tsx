import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { App } from "@/App";
import type { Schema } from "@/lib/api/client";
import type { Rules } from "@/lib/rules";
import { resetSearches } from "@/lib/searches";
import { resetThemeStore } from "@/ui/theme";
import {
    AVERY,
    failure,
    fakeApi,
    routes,
    type FakeCall,
    type FakeReply,
    type FakeRoute,
    type FakeTable,
} from "@/test/fakeApi";
import { fakeDevAuth } from "@/test/fakeAuth";
import { must } from "@/test/helpers";

let restore: (() => void) | undefined;
let undo: (() => void) | undefined;
let calls: FakeCall[] = [];

/** The rules as the API keeps them: each field sent, over what was stored. */
function stored(sent: Schema<"RulesChange">): Rules {
    return {
        ...AVERY.rules,
        ...Object.fromEntries(Object.entries(sent).filter(([, value]) => value != null)),
    };
}

function start(
    settings: Rules = AVERY.rules,
    put: FakeRoute<"PUT /api/settings"> = (body) => ({ body: stored(body) }),
    extra: FakeTable = routes({}),
    resetUrl = true,
) {
    const api = fakeApi(
        {
            "GET /api/me": { body: AVERY },
            "GET /api/searches": { body: [] },
            "GET /api/settings": { body: settings },
            "PUT /api/settings": put,
            "GET /api/connections": { body: [] },
            "GET /api/never-contact": { body: [] },
            "GET /api/decisions": { body: { decisions: [], before: null } },
            "GET /api/settings/usage": {
                body: {
                    sends_today: 3,
                    daily_limit: 40,
                    quiet_until: null,
                    tz: "America/Toronto",
                    paused: false,
                },
            },
        },
        extra,
    );
    restore = api.restore;
    undo = fakeDevAuth({ signedIn: true }).restore;
    calls = api.calls;
    if (resetUrl) window.history.replaceState(null, "", "/rules");
    render(<App />);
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

function saveButtons() {
    return screen.getAllByRole("button", { name: "Save changes" });
}

describe("Ground rules", () => {
    it("blocks saving a broken rule and says why", async () => {
        start();
        await screen.findByRole("heading", { name: "Ground rules" });
        fireEvent.change(screen.getByLabelText("Send at most"), { target: { value: "0" } });
        fireEvent.click(must(saveButtons()[0]));
        expect(await screen.findByText("Use a whole number from 1 to 200.")).toBeTruthy();
        expect(calls.some((c) => c.method === "PUT")).toBe(false);
    });

    it("edits the default sequence and refuses a step past day 60", async () => {
        start();
        await screen.findByRole("heading", { name: "Ground rules" });
        fireEvent.click(screen.getByRole("button", { name: "Add step" }));
        fireEvent.change(screen.getByLabelText("Day for step 4"), { target: { value: "61" } });
        fireEvent.click(must(saveButtons()[0]));
        expect(await screen.findByText("Days are whole numbers from 0 to 60.")).toBeTruthy();
        expect(calls.some((c) => c.method === "PUT")).toBe(false);
        fireEvent.change(screen.getByLabelText("Day for step 4"), { target: { value: "12" } });
        fireEvent.change(screen.getByLabelText("Channel for step 4"), {
            target: { value: "linkedin" },
        });
        fireEvent.click(must(saveButtons()[0]));
        await screen.findByText(/Your rules are saved/);
        expect(calls.find((c) => c.method === "PUT")?.body).toMatchObject({
            sequence: [
                { day: 0, channel: "email" },
                { day: 3, channel: "email" },
                { day: 7, channel: "linkedin" },
                { day: 12, channel: "linkedin" },
            ],
        });
    });

    it("keeps the cursor in a hand-off rule when the one above it is removed", async () => {
        start();
        await screen.findByRole("heading", { name: "Ground rules" });
        const second = must(AVERY.rules.handoff[1]);
        screen.getByLabelText<HTMLInputElement>("Hand-off rule 2").focus();
        fireEvent.click(must(screen.getAllByRole("button", { name: "Remove" })[0]));
        const focused = document.activeElement;
        expect(focused instanceof HTMLInputElement ? focused.value : null).toBe(second);
        expect(screen.getByLabelText<HTMLInputElement>("Hand-off rule 1").value).toBe(second);
    });

    it("keeps an edit made before the settings refresh arrives, even one that cleans to the same rules", async () => {
        let answer: ((reply: FakeReply<"GET /api/settings">) => void) | undefined;
        const api = fakeApi({
            "GET /api/me": { body: AVERY },
            "GET /api/searches": { body: [] },
            "GET /api/settings": () =>
                new Promise<FakeReply<"GET /api/settings">>((resolve) => (answer = resolve)),
            "GET /api/connections": { body: [] },
            "GET /api/never-contact": { body: [] },
            "GET /api/decisions": { body: { decisions: [], before: null } },
        });
        restore = api.restore;
        undo = fakeDevAuth({ signedIn: true }).restore;
        window.history.replaceState(null, "", "/rules");
        render(<App />);
        await screen.findByRole("heading", { name: "Ground rules" });
        const first = must(AVERY.rules.handoff[0]);
        fireEvent.change(screen.getByLabelText("New hand-off rule"), {
            target: { value: ` ${first.toUpperCase()} ` },
        });
        fireEvent.click(screen.getByRole("button", { name: "Add" }));
        const added = `Hand-off rule ${String(AVERY.rules.handoff.length + 1)}`;
        expect(screen.getByLabelText(added)).toBeTruthy();
        must(answer)({ body: AVERY.rules });
        await new Promise((resolve) => setTimeout(resolve, 0));
        expect(screen.getByLabelText<HTMLInputElement>(added).value).toBe(first.toUpperCase());
    });

    it("shows the API's error when saving fails", async () => {
        start(AVERY.rules, failure(500, { detail: "boom" }));
        await screen.findByRole("heading", { name: "Ground rules" });
        fireEvent.change(screen.getByLabelText("Send at most"), { target: { value: "30" } });
        fireEvent.click(must(saveButtons()[0]));
        expect(await screen.findByText("Your rules couldn't be saved. Try again.")).toBeTruthy();
    });

    it("refuses what isn't an address, and adds one trimmed and lowercased", async () => {
        start(
            AVERY.rules,
            undefined,
            routes({
                "GET /api/never-contact": { body: [] },
                "POST /api/never-contact": (body) => ({
                    status: 201,
                    body: {
                        person_id: "p3",
                        name: "Pat",
                        email: body.value,
                        emails: [body.value],
                        linkedin: null,
                        reason: "by_you",
                        since: "2026-11-28T10:00:00Z",
                    },
                }),
            }),
        );
        const list = await screen.findByRole("region", { name: "Never contact" });
        const box = within(list).getByLabelText("Email address or LinkedIn profile URL");
        fireEvent.change(box, { target: { value: "not an address" } });
        fireEvent.click(within(list).getByRole("button", { name: "Add to the list" }));
        expect(within(list).getByRole("alert").textContent).toMatch(/^That isn't an email address/);
        expect(calls.some((c) => c.method === "POST")).toBe(false);

        fireEvent.change(box, { target: { value: "  Pat@Rival.example " } });
        fireEvent.click(within(list).getByRole("button", { name: "Add to the list" }));
        await within(list).findByText(
            "pat@rival.example is on the list. Parley won't contact them, and anything waiting for them has stopped.",
        );
        expect(
            calls.find((c) => c.method === "POST" && c.path === "/api/never-contact")?.body,
        ).toEqual({ value: "pat@rival.example" });
    });

    it("says when no one is on the list, and when it can't be loaded", async () => {
        start();
        const list = await screen.findByRole("region", { name: "Never contact" });
        await within(list).findByText(/^No one yet\./);
        cleanup();
        restore?.();
        undo?.();

        start(
            AVERY.rules,
            undefined,
            routes({ "GET /api/never-contact": { status: 500, body: { detail: "boom" } } }),
        );
        const failed = await screen.findByRole("region", { name: "Never contact" });
        expect((await within(failed).findByRole("alert")).textContent).toBe(
            "The list couldn't be loaded.",
        );
    });

    it("shows today's sends against the limit and whether it's quiet hours", async () => {
        start(
            AVERY.rules,
            undefined,
            routes({
                "GET /api/settings/usage": {
                    body: {
                        sends_today: 40,
                        daily_limit: 40,
                        quiet_until: "2026-11-29T13:00:00Z",
                        tz: "America/Toronto",
                        paused: false,
                    },
                },
            }),
        );
        expect((await screen.findByTestId("sends-today")).textContent).toBe("40 of 40 sent today");
        expect((await screen.findByTestId("quiet-now")).textContent).toBe(
            "It's quiet hours now, so approved emails wait until 8:00 AM. Today's limit is reached, so more emails go out tomorrow.",
        );
    });

    it("says when there are no decisions yet", async () => {
        start();
        const card = await screen.findByRole("region", { name: "Recent decisions" });
        await within(card).findByText(/^No decisions yet\./);
    });
});
