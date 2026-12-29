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
import { must } from "@/test/must";

let restore: (() => void) | undefined;
let undo: (() => void) | undefined;
let calls: FakeCall[] = [];

/** The rules as the API keeps them: what was sent, with the defaults for anything left out. */
function stored(sent: Schema<"Rules-Input">): Rules {
    return {
        ...sent,
        answers: sent.answers ?? AVERY.rules.answers,
        exclude: { ...AVERY.rules.exclude, ...sent.exclude },
        footer: { ...AVERY.rules.footer, ...sent.footer },
        handoff: sent.handoff ?? AVERY.rules.handoff,
        quiet_hours: { ...AVERY.rules.quiet_hours, ...sent.quiet_hours },
        sequence: sent.sequence ?? AVERY.rules.sequence,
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
    it("starts clean, saves a changed rule and confirms it", async () => {
        start({ ...AVERY.rules, daily_limit: 40 });
        await screen.findByRole("heading", { name: "Ground rules" });
        expect(must(saveButtons()[0]).hasAttribute("disabled")).toBe(true);

        fireEvent.click(screen.getByRole("radio", { name: /Autopilot/ }));
        fireEvent.change(screen.getByLabelText("Send at most"), { target: { value: "25" } });
        fireEvent.change(screen.getByLabelText("Keep about"), { target: { value: "30" } });
        fireEvent.click(screen.getByRole("checkbox", { name: /Opt-outs/ }));
        fireEvent.change(screen.getByLabelText("Email domains"), {
            target: { value: "Acme.com\nrival.example" },
        });
        expect(screen.getByText("You have unsaved changes.")).toBeTruthy();
        fireEvent.click(must(saveButtons()[0]));

        expect(
            await screen.findByText("Your rules are saved. They apply from the next action."),
        ).toBeTruthy();
        const put = calls.find((c) => c.method === "PUT");
        expect(put?.body).toMatchObject({
            autonomy: "autopilot",
            daily_limit: 25,
            target: 30,
            answers: ["not_now", "question"],
            exclude: { companies: [], domains: ["acme.com", "rival.example"] },
            // Fields Settings owns go back as they were.
            footer: AVERY.rules.footer,
            brief_at: AVERY.rules.brief_at,
        });
    });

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

    it("pauses everything and resumes", async () => {
        start(
            AVERY.rules,
            undefined,
            routes({
                "POST /api/settings/pause": { body: { paused_at: "2026-11-28T10:00:00Z" } },
                "POST /api/settings/resume": { body: { paused_at: null } },
            }),
        );
        await screen.findByRole("heading", { name: "Ground rules" });
        fireEvent.click(screen.getByRole("button", { name: "Pause everything" }));
        await screen.findByRole("button", { name: "Resume everything" });
        expect(screen.getByTestId("pause-state").textContent).toMatch(/^Everything is paused\./);
        fireEvent.click(screen.getByRole("button", { name: "Resume everything" }));
        await screen.findByRole("button", { name: "Pause everything" });
        expect(calls.filter((c) => c.method === "POST").map((c) => c.path)).toEqual([
            "/api/settings/pause",
            "/api/settings/resume",
        ]);
    });

    it("adds and removes hand-off rules", async () => {
        start();
        await screen.findByRole("heading", { name: "Ground rules" });
        fireEvent.change(screen.getByLabelText("New hand-off rule"), {
            target: { value: "asks about visas" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Add" }));
        expect(screen.getByLabelText<HTMLInputElement>("Hand-off rule 4").value).toBe(
            "asks about visas",
        );
        fireEvent.click(must(screen.getAllByRole("button", { name: "Remove" })[0]));
        fireEvent.click(must(saveButtons()[0]));
        await screen.findByText(/Your rules are saved/);
        expect(calls.find((c) => c.method === "PUT")?.body).toMatchObject({
            handoff: ["asks about visas or terms", "asks to speak to a person", "asks about visas"],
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

    it("lists who Parley never contacts, adds an address and lifts only the ones added by hand", async () => {
        let rows: Schema<"NeverContactOut">[] = [
            {
                person_id: "p1",
                name: "Ethan Brooks",
                email: "ethan.brooks@example.com",
                emails: ["ethan.brooks@example.com"],
                linkedin: null,
                reason: "opted_out",
                since: "2026-11-02T10:00:00Z",
            },
            {
                person_id: "p2",
                name: "Old Friend",
                email: "old.friend@example.com",
                emails: ["old.friend@example.com"],
                linkedin: null,
                reason: "by_you",
                since: "2026-11-01T10:00:00Z",
            },
        ];
        start(
            AVERY.rules,
            undefined,
            routes({
                "GET /api/never-contact": () => ({ body: rows }),
                "POST /api/never-contact": (body) => {
                    const row: Schema<"NeverContactOut"> = {
                        person_id: "p3",
                        name: "Pat",
                        email: body.value,
                        emails: [body.value],
                        linkedin: null,
                        reason: "by_you",
                        since: "2026-11-28T10:00:00Z",
                    };
                    rows = [row, ...rows];
                    return { status: 201, body: row };
                },
                "DELETE /api/never-contact/p2": () => ({ status: 204 }),
            }),
        );
        const list = await screen.findByRole("region", { name: "Never contact" });
        await within(list).findByText("ethan.brooks@example.com");
        expect(within(list).getByText(/Unsubscribed/)).toBeTruthy();
        expect(
            within(list).queryByRole("button", { name: "Remove ethan.brooks@example.com" }),
        ).toBeNull();
        expect(within(list).getByText("Stays on the list")).toBeTruthy();

        const box = within(list).getByLabelText("Email address or LinkedIn profile URL");
        fireEvent.change(box, { target: { value: "not an address" } });
        fireEvent.click(within(list).getByRole("button", { name: "Add to the list" }));
        expect(within(list).getByRole("alert").textContent).toMatch(/^That isn't an email address/);

        fireEvent.change(box, { target: { value: "  Pat@Rival.example " } });
        fireEvent.click(within(list).getByRole("button", { name: "Add to the list" }));
        await within(list).findByText(
            "pat@rival.example is on the list. Parley won't contact them, and anything waiting for them has stopped.",
        );
        expect(
            calls.find((c) => c.method === "POST" && c.path === "/api/never-contact")?.body,
        ).toEqual({ value: "pat@rival.example" });

        fireEvent.click(
            within(list).getByRole("button", { name: "Remove old.friend@example.com" }),
        );
        await within(list).findByText("old.friend@example.com is off the list.");
        expect(
            within(list).queryByRole("button", { name: "Remove old.friend@example.com" }),
        ).toBeNull();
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

    it("shows the Gmail it sends from, coming back here after Google", async () => {
        start(
            AVERY.rules,
            undefined,
            routes({
                "GET /api/connections": {
                    body: [
                        {
                            provider: "gmail",
                            handle: "avery@northwind.example",
                            status: "ok",
                            failure: null,
                            checked_at: null,
                            created_at: "2026-11-20T10:00:00Z",
                        },
                    ],
                },
            }),
        );
        const gmail = await screen.findByRole("region", { name: "Gmail" });
        await within(gmail).findByText(/avery@northwind\.example/);
    });

    it("lists recent decisions in the API's words with their search, and loads older ones", async () => {
        const row = (id: string, text: string): Schema<"DecisionOut"> => ({
            id,
            kind: "person",
            status: "resolved",
            search_id: "s1",
            search_title: "Senior Backend Engineer",
            candidate_id: "c1",
            message_id: null,
            person_id: "p1",
            person_name: "Maya Okafor",
            payload: {},
            answer: {},
            answers: [],
            card_key: "person:candidate:c1",
            created_at: "2026-11-27T14:00:00Z",
            resolved_at: "2026-11-27T15:00:00Z",
            text,
        });
        const page1 = {
            decisions: [
                row("d1", "Approved Maya Okafor"),
                row("d3", "Accepted the rubric change"),
                row("d4", "Sent the answer to Fatima Haddad"),
            ],
            before: "d4",
        };
        const page2 = { decisions: [row("d5", "Skipped Daniel Reyes")], before: null };
        const asked: URL[] = [];
        start(
            AVERY.rules,
            undefined,
            routes({
                "GET /api/decisions": (_body, url) => {
                    asked.push(url);
                    return { body: url.searchParams.get("before") === "d4" ? page2 : page1 };
                },
            }),
        );
        const card = await screen.findByRole("region", { name: "Recent decisions" });
        const list = await within(card).findByRole("list", { name: "Decisions" });
        const items = within(list).getAllByRole("listitem");
        expect(items.map((i) => i.textContent)).toEqual([
            expect.stringContaining("Approved Maya OkaforSenior Backend Engineer"),
            expect.stringContaining("Accepted the rubric change"),
            expect.stringContaining("Sent the answer to Fatima Haddad"),
        ]);
        expect(asked[0]?.searchParams.get("status")).toBe("resolved");

        fireEvent.click(within(card).getByRole("button", { name: "Show older" }));
        await within(card).findByText("Skipped Daniel Reyes", { exact: false });
        expect(within(card).queryByRole("button", { name: "Show older" })).toBeNull();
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

    it("says when today's sends can't be loaded, and Try again reads them", async () => {
        let fail = true;
        start(
            AVERY.rules,
            undefined,
            routes({
                "GET /api/settings/usage": () =>
                    fail
                        ? failure(500, { detail: "boom" })
                        : {
                              body: {
                                  sends_today: 2,
                                  daily_limit: 40,
                                  quiet_until: null,
                                  tz: "America/Toronto",
                                  paused: false,
                              },
                          },
            }),
        );
        expect(
            (await screen.findByText("Today's sends couldn't be loaded.")).getAttribute("role"),
        ).toBe("alert");
        fail = false;
        fireEvent.click(must(screen.getAllByRole("button", { name: "Try again" })[0]));
        expect((await screen.findByTestId("sends-today")).textContent).toBe("2 of 40 sent today");
        expect(screen.getByTestId("quiet-now").textContent).toBe("It isn't quiet hours now.");
    });

    it("says when there are no decisions yet, and when they can't be loaded", async () => {
        start();
        const card = await screen.findByRole("region", { name: "Recent decisions" });
        await within(card).findByText(/^No decisions yet\./);
        cleanup();
        restore?.();
        undo?.();

        let fail = true;
        start(
            AVERY.rules,
            undefined,
            routes({
                "GET /api/decisions": () =>
                    fail
                        ? { status: 500, body: { detail: "boom" } }
                        : { body: { decisions: [], before: null } },
            }),
        );
        const failed = await screen.findByRole("region", { name: "Recent decisions" });
        expect((await within(failed).findByRole("alert")).textContent).toBe(
            "The recent decisions couldn't be loaded.",
        );
        fail = false;
        fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
        await within(failed).findByText(/^No decisions yet\./);
    });
});
