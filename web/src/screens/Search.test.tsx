import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/App";
import type { Schema } from "@/lib/api/client";
import type { CardOf, CardOut } from "@/lib/api/conversation";
import { cardStore } from "@/lib/cards";
import type { Rules } from "@/lib/rules";
import { resetSearches } from "@/lib/searches";
import { PLAN_BRIEF } from "@/test/cards";
import { freezeClock, todayAt } from "@/test/clock";
import { AVERY, fakeApi, routes, type FakeReply, type FakeTable } from "@/test/fakeApi";
import { fakeDevAuth } from "@/test/fakeAuth";
import { must } from "@/test/must";

let restore: (() => void)[] = [];

beforeEach(() => {
    freezeClock();
    resetSearches();
    cardStore.reset();
    localStorage.clear();
    restore.push(fakeDevAuth({ signedIn: true }).restore);
});

afterEach(() => {
    cleanup();
    for (const r of restore) r();
    restore = [];
    vi.useRealTimers();
    window.history.replaceState(null, "", "/");
});

const EFFECTIVE: Rules = {
    autonomy: "intros",
    target: 20,
    sequence: [
        { day: 0, channel: "email", label: "Intro" },
        { day: 3, channel: "email", label: "Follow-up" },
    ],
    answers: ["not_now"],
    handoff: ["asks about pay"],
    daily_limit: 40,
    quiet_hours: { from: "19:00", to: "08:00", tz: "America/Toronto" },
    exclude: { companies: [], domains: [] },
    footer: { name: "Avery Chen", address: "" },
    brief_at: "07:00",
    credits: 500,
};
const SEARCH: Schema<"SearchOut"> = {
    id: "s1",
    title: "Senior Backend Engineer, Payments",
    status: "draft",
    closed_reason: null,
    brief: PLAN_BRIEF,
    rules: {
        autonomy: null,
        target: null,
        sequence: null,
        answers: null,
        handoff: null,
        credits: null,
    },
    effective: EFFECTIVE,
    pipeline: {
        found: 0,
        approved: 0,
        contacted: 0,
        replied: 0,
        interested: 0,
        handed_off: 0,
        skipped: 0,
        declined: 0,
        in_outreach: 0,
    },
    next_step: null,
    status_line: "Draft · not started",
    needs: 1,
    started_at: null,
    closed_at: null,
    created_at: "2026-11-27T10:00:00Z",
};
const RUNNING: Schema<"SearchOut"> = {
    ...SEARCH,
    status: "running",
    status_line: "Running · 18 in outreach · next send tomorrow 9:00",
    pipeline: {
        found: 64,
        approved: 4,
        contacted: 12,
        replied: 3,
        interested: 2,
        handed_off: 1,
        skipped: 40,
        declined: 2,
        in_outreach: 18,
    },
};
const USER_MSG: Schema<"TurnOut"> = {
    id: "m1",
    search_id: "s1",
    speaker: "you",
    kind: "message",
    body: "Here's the payments role.",
    cards: [{ type: "file", ref: "file:k1" }],
    attachments: [],
    created_at: todayAt(9, 0),
};
const PLAN_MSG: Schema<"TurnOut"> = {
    ...USER_MSG,
    id: "m2",
    speaker: "parley",
    body: "Here's the plan. **Change anything** before I start.",
    cards: [{ type: "plan", ref: "search:s1" }],
    created_at: todayAt(9, 1),
};
const PLAN_CARD: CardOf<"plan"> = {
    type: "plan",
    ref: "search:s1",
    key: "plan:search:s1",
    search_id: "s1",
    title: SEARCH.title,
    status: "draft",
    brief: PLAN_BRIEF,
    rules: SEARCH.rules,
    effective: EFFECTIVE,
    missing: [],
    can_start: true,
};
const FILE_CARD: CardOf<"file"> = {
    type: "file",
    ref: "file:k1",
    key: "file:file:k1",
    file_key: "k1",
    name: "jd.pdf",
    content_type: "application/pdf",
    size: 2048,
    pages: 2,
    lines: ["Senior Backend Engineer"],
    text: null,
    url: null,
};

function sse(events: [string, object][]): string {
    return events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");
}

function setup(
    extra: FakeTable = routes({}),
    messages: Schema<"TurnOut">[] = [USER_MSG, PLAN_MSG],
) {
    const api = fakeApi(
        {
            "GET /api/me": { body: AVERY },
            "GET /api/searches": {
                body: [
                    {
                        id: "s1",
                        title: SEARCH.title,
                        status: "draft",
                        needs: 1,
                        status_line: SEARCH.status_line,
                    },
                ],
            },
            "GET /api/searches/s1": { body: SEARCH },
            "GET /api/turns": { body: { turns: messages, before: null } },
            "GET /api/cards": (_b, url) => ({
                body: url.searchParams.getAll("ref").map((k): CardOut =>
                    k.startsWith("plan:")
                        ? PLAN_CARD
                        : k.startsWith("file:")
                          ? FILE_CARD
                          : {
                                type: "unavailable",
                                key: k,
                                ref: k,
                                reason: "not_found",
                                card_type: "x",
                                message: "Gone.",
                            },
                ),
            }),
        },
        extra,
    );
    restore.push(api.restore);
    return api;
}

function open(path = "/searches/s1") {
    window.history.replaceState(null, "", path);
    render(<App />);
}

/** Opens the menu under the title chip in the top bar, where the status line, pipeline, view
    switch, autonomy and controls live. */
async function openMenu() {
    const chip = await waitFor(() => {
        const button = document.querySelector<HTMLButtonElement>("header button[aria-expanded]");
        if (!button) throw new Error("The top bar has no title chip yet.");
        return button;
    });
    if (chip.getAttribute("aria-expanded") !== "true") fireEvent.click(chip);
}

describe("the search conversation", () => {
    it("shows the thread with its day, both speakers and their cards", async () => {
        setup();
        open();
        const log = await screen.findByRole("log", { name: "Conversation" });
        expect(within(log).getByRole("separator", { name: "Today" })).toBeTruthy();
        expect(await within(log).findByText("Here's the payments role.")).toBeTruthy();
        const parley = within(log).getByRole("article", { name: "Parley" });
        expect(within(parley).getByText("Change anything").tagName).toBe("B");
        expect(
            await within(parley).findByRole("region", { name: `Plan: ${SEARCH.title}` }),
        ).toBeTruthy();
        expect(await within(log).findByRole("region", { name: "File: jd.pdf" })).toBeTruthy();
        expect(screen.getByRole("heading", { level: 1, name: SEARCH.title })).toBeTruthy();
    });

    it("streams a reply in, then shows what the API stored", async () => {
        let page = 0;
        const api = setup(
            routes({
                "GET /api/turns": () => {
                    page++;
                    const extra =
                        page > 1
                            ? [
                                  {
                                      ...USER_MSG,
                                      id: "m3",
                                      body: "Set the bar to 85",
                                      cards: [],
                                      created_at: todayAt(9, 5),
                                  },
                                  {
                                      ...PLAN_MSG,
                                      id: "m4",
                                      body: "Done. I updated the line section.",
                                      created_at: todayAt(9, 6),
                                  },
                              ]
                            : [];
                    return { body: { turns: [USER_MSG, PLAN_MSG, ...extra], before: null } };
                },
                "POST /api/chat": {
                    raw: sse([
                        ["message", { id: "m4", speaker: "parley" }],
                        ["status", { text: "Updating the plan" }],
                        ["text", { delta: "Done. I updated " }],
                        ["text", { delta: "the line section." }],
                        ["card", { type: "plan", ref: "search:s1", key: "plan:search:s1" }],
                        ["done", { id: "m4" }],
                    ]),
                },
            }),
        );
        open();
        await screen.findByRole("region", { name: `Plan: ${SEARCH.title}` });
        const box = screen.getByLabelText<HTMLTextAreaElement>("Message Parley");
        fireEvent.change(box, { target: { value: "Set the bar to 85" } });
        fireEvent.keyDown(box, { key: "Enter" });
        expect(await screen.findByText("Done. I updated the line section.")).toBeTruthy();
        await waitFor(() => {
            expect(screen.getAllByRole("article", { name: "Parley" })).toHaveLength(2);
        });
        const sent = api.calls.find((c) => c.method === "POST" && c.path === "/api/chat");
        expect(sent?.body).toEqual({ search_id: "s1", body: "Set the bar to 85" });
        expect(box.value).toBe("");
        // The plan card was read again after the reply, since chat can change the brief.
        await waitFor(() => {
            expect(api.calls.filter((c) => c.path === "/api/cards").length).toBeGreaterThan(1);
        });
    });

    it("gives the message back when the API refuses it", async () => {
        setup(
            routes({
                "POST /api/chat": {
                    status: 404,
                    body: { detail: { code: "not_found", message: "That file wasn't found." } },
                },
            }),
        );
        open();
        const box = await screen.findByLabelText<HTMLTextAreaElement>("Message Parley");
        fireEvent.change(box, { target: { value: "Try this" } });
        fireEvent.click(screen.getByRole("button", { name: "Send" }));
        expect((await screen.findByText("That file wasn't found.")).getAttribute("role")).toBe(
            "alert",
        );
        expect(box.value).toBe("Try this");
    });

    it("sets Parley's own updates apart from its replies", async () => {
        const update: Schema<"TurnOut"> = {
            ...PLAN_MSG,
            id: "m3",
            kind: "update",
            body: "Found 14 people overnight, 5 above your line.",
            cards: [],
            created_at: todayAt(9, 30),
        };
        setup(routes({ "GET /api/searches/s1": { body: RUNNING } }), [USER_MSG, PLAN_MSG, update]);
        open();
        const log = await screen.findByRole("log", { name: "Conversation" });
        const posted = await within(log).findByRole("article", { name: "Parley, update" });
        expect(posted.textContent).toContain("Found 14 people overnight, 5 above your line.");
        expect(posted.textContent).toContain("Update");
        expect(within(log).getAllByRole("article", { name: "Parley" })).toHaveLength(1);
    });

    it("shows the status line and pipeline, and changes the search's autonomy", async () => {
        let rules: Record<string, unknown> = {};
        const api = setup(
            routes({
                "GET /api/searches/s1": () => ({
                    body: {
                        ...RUNNING,
                        rules: { ...RUNNING.rules, ...rules },
                        effective: { ...EFFECTIVE, ...rules },
                    },
                }),
                "PATCH /api/searches/s1": (body) => {
                    rules = body.rules ?? {};
                    return {
                        body: {
                            ...RUNNING,
                            rules: { ...RUNNING.rules, ...rules },
                            effective: { ...EFFECTIVE, ...rules },
                        },
                    };
                },
            }),
        );
        open();
        await openMenu();
        await waitFor(() => {
            expect(screen.getByTestId("status-line").textContent).toBe(
                "Running · 18 in outreach · next send tomorrow 9:00",
            );
        });
        const strip = screen.getByRole("list", { name: "Pipeline" });
        expect(
            within(strip)
                .getAllByRole("listitem")
                .map((li) => li.textContent),
        ).toEqual([
            "64Found",
            "4Approved",
            "12Contacted",
            "3Replied",
            "2Interested",
            "1Handed off",
        ]);
        const autonomy = screen.getByLabelText<HTMLSelectElement>("Autonomy for this search");
        expect(autonomy.value).toBe("intros");
        fireEvent.change(autonomy, { target: { value: "autopilot" } });
        await waitFor(() => {
            expect(api.calls.find((c) => c.method === "PATCH")?.body).toEqual({
                rules: { autonomy: "autopilot" },
            });
        });
        await waitFor(() => {
            expect(screen.getByLabelText<HTMLSelectElement>("Autonomy for this search").value).toBe(
                "autopilot",
            );
        });
    });

    it("opens the pipeline at a stage from the strip, and the plan from the switch", async () => {
        const people: Schema<"PeoplePage"> = {
            people: [
                {
                    candidate_id: "c1",
                    person_id: "p1",
                    name: "Priya Raman",
                    title: "Staff Engineer",
                    company: "Lumen Pay",
                    location: "Toronto",
                    search_id: "s1",
                    search_title: SEARCH.title,
                    search_status: "running",
                    stage: "contacted",
                    fit: 91,
                    next_step: null,
                    next_step_line: "Follow-up sends Thu 9:00 unless Priya replies",
                    paused: false,
                    do_not_contact: null,
                    card_key: "person:candidate:c1",
                    created_at: todayAt(8),
                },
            ],
            counts: {
                new: 0,
                approved: 4,
                contacted: 12,
                replied: 3,
                interested: 2,
                handed_off: 1,
                skipped: 40,
                declined: 2,
            },
            total: 12,
            before: null,
        };
        const api = setup(
            routes({
                "GET /api/searches/s1": { body: RUNNING },
                "GET /api/people": { body: people },
            }),
        );
        open();
        await openMenu();
        const strip = await screen.findByRole("list", { name: "Pipeline" });
        fireEvent.click(within(strip).getByRole("button", { name: /Contacted/ }));
        await waitFor(() => {
            expect(window.location.search).toBe("?view=pipeline&stage=contacted");
        });
        const list = await screen.findByRole("list", { name: "People" });
        expect(within(list).getByText("Priya Raman")).toBeTruthy();
        expect(
            within(list).getByText("Follow-up sends Thu 9:00 unless Priya replies"),
        ).toBeTruthy();
        const call = api.calls.find((c) => c.path === "/api/people");
        expect(call?.url).toContain("search=s1");
        expect(call?.url).toContain("stage=contacted");
        expect(screen.getByRole("tab", { name: /Contacted/, selected: true })).toBeTruthy();

        await openMenu();
        fireEvent.click(screen.getByRole("tab", { name: "Plan" }));
        expect(await screen.findByRole("region", { name: `Plan: ${SEARCH.title}` })).toBeTruthy();
        expect(window.location.search).toBe("?view=plan");
        await openMenu();
        fireEvent.click(screen.getByRole("tab", { name: "Thread" }));
        expect(await screen.findByRole("log", { name: "Conversation" })).toBeTruthy();
    });

    it("pauses a running search and resumes it", async () => {
        let status: Schema<"SearchOut">["status"] = "running";
        const api = setup(
            routes({
                "GET /api/searches/s1": () => ({ body: { ...RUNNING, status } }),
                "POST /api/searches/s1/pause": () => {
                    status = "paused";
                    return { body: { ...RUNNING, status } };
                },
                "POST /api/searches/s1/resume": () => {
                    status = "running";
                    return { body: { ...RUNNING, status } };
                },
            }),
        );
        open();
        await openMenu();
        fireEvent.click(await screen.findByRole("button", { name: "Pause" }));
        fireEvent.click(await screen.findByRole("button", { name: "Resume" }));
        await screen.findByRole("button", { name: "Pause" });
        expect(status).toBe("running");
        expect(api.calls.filter((c) => c.method === "POST").map((c) => c.path)).toEqual([
            "/api/searches/s1/pause",
            "/api/searches/s1/resume",
        ]);
    });

    it("keeps a pause on screen when an older read of the search lands after it", async () => {
        let answer: ((reply: FakeReply<"GET /api/searches/s1">) => void) | undefined;
        setup(
            routes({
                "GET /api/searches": {
                    body: [
                        {
                            id: "s1",
                            title: SEARCH.title,
                            status: "running",
                            needs: 0,
                            status_line: RUNNING.status_line,
                        },
                    ],
                },
                "GET /api/searches/s1": () =>
                    new Promise<FakeReply<"GET /api/searches/s1">>((resolve) => {
                        answer = resolve;
                    }),
                "POST /api/searches/s1/pause": { body: { ...RUNNING, status: "paused" } },
            }),
        );
        open();
        await openMenu();
        fireEvent.click(await screen.findByRole("button", { name: "Pause" }));
        await screen.findByRole("button", { name: "Resume" });
        await act(async () => {
            must(answer)({ body: RUNNING });
            await Promise.resolve();
        });
        expect(screen.getByRole("button", { name: "Resume" })).toBeTruthy();
        expect(screen.queryByRole("button", { name: "Pause" })).toBeNull();
    });

    it("closes a search as filled", async () => {
        const api = setup(
            routes({
                "GET /api/searches/s1": { body: RUNNING },
                "POST /api/searches/s1/close": (body) => ({
                    body: { ...RUNNING, status: "closed", closed_reason: body.reason },
                }),
            }),
        );
        open();
        await openMenu();
        fireEvent.click(await screen.findByRole("button", { name: "Close" }));
        fireEvent.click(await screen.findByRole("button", { name: "The role is filled" }));
        await waitFor(() => {
            expect(api.calls.find((c) => c.path === "/api/searches/s1/close")?.body).toEqual({
                reason: "filled",
            });
        });
        expect(
            await screen.findByText(/Closed as filled\. Every sequence has stopped\./),
        ).toBeTruthy();
        expect(screen.queryByRole("button", { name: "Pause" })).toBeNull();
    });

    it("says when a search isn't there or the thread fails to load", async () => {
        setup(
            routes({
                "GET /api/searches/s1": {
                    status: 404,
                    body: { detail: { code: "not_found", message: "That search wasn't found." } },
                },
            }),
        );
        open();
        expect(await screen.findByRole("heading", { name: "Search not found" })).toBeTruthy();
        cleanup();
        setup(routes({ "GET /api/turns": { status: 500, body: "boom" } }));
        open();
        expect(await screen.findByText("The conversation couldn't be loaded.")).toBeTruthy();
        expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
    });

    it("invites a description when the thread is empty", async () => {
        setup(routes({}), []);
        open();
        expect(await screen.findByText("Nothing here yet.")).toBeTruthy();
        expect(screen.getByPlaceholderText("Reply to adjust the plan")).toBeTruthy();
    });
});

describe("New search", () => {
    it("creates a draft, opens its thread and sends the description there", async () => {
        let created = false;
        const api = setup(
            routes({
                "POST /api/searches": () => {
                    created = true;
                    return { status: 201, body: { ...SEARCH, title: "New search" } };
                },
                "GET /api/turns": () => ({ body: { turns: created ? [] : [], before: null } }),
                "POST /api/chat": {
                    raw: sse([
                        ["message", { id: "m9", speaker: "parley" }],
                        ["text", { delta: "Here's a plan." }],
                        ["done", { id: "m9" }],
                    ]),
                },
            }),
        );
        open("/new");
        expect(await screen.findByRole("heading", { name: "New search", level: 1 })).toBeTruthy();
        const box = screen.getByLabelText("Job description");
        fireEvent.change(box, {
            target: { value: "Senior Backend Engineer at Northwind, Toronto." },
        });
        fireEvent.keyDown(box, { key: "Enter" });
        await waitFor(() => {
            expect(window.location.pathname).toBe("/searches/s1");
        });
        await waitFor(() => {
            expect(api.calls.some((c) => c.method === "POST" && c.path === "/api/chat")).toBe(true);
        });
        expect(api.calls.find((c) => c.method === "POST" && c.path === "/api/chat")?.body).toEqual({
            search_id: "s1",
            body: "Senior Backend Engineer at Northwind, Toronto.",
        });
    });

    it("uploads an attachment first and sends its key", async () => {
        const api = setup(
            routes({
                "POST /api/files": {
                    status: 201,
                    body: {
                        key: "k7",
                        name: "jd.txt",
                        content_type: "text/plain",
                        size: 9,
                        pages: 1,
                        text: "Job text",
                    },
                },
                "POST /api/searches": { status: 201, body: SEARCH },
                "POST /api/chat": {
                    raw: sse([
                        ["message", { id: "m9", speaker: "parley" }],
                        ["done", { id: "m9" }],
                    ]),
                },
            }),
        );
        open("/new");
        const input = await screen.findByTestId("attach-input");
        act(() => {
            fireEvent.change(input, {
                target: { files: [new File(["Job text"], "jd.txt", { type: "text/plain" })] },
            });
        });
        const list = await screen.findByRole("list", { name: "Attached files" });
        await waitFor(() => {
            expect(within(list).getByText("1 page")).toBeTruthy();
        });
        fireEvent.click(screen.getByRole("button", { name: "Send" }));
        await waitFor(() => {
            expect(api.calls.some((c) => c.method === "POST" && c.path === "/api/chat")).toBe(true);
        });
        expect(api.calls.find((c) => c.method === "POST" && c.path === "/api/chat")?.body).toEqual({
            search_id: "s1",
            body: "",
            files: ["k7"],
        });
    });

    it("refuses a file it can't read before uploading it", async () => {
        const api = setup();
        open("/new");
        const input = await screen.findByTestId("attach-input");
        fireEvent.change(input, { target: { files: [new File(["x"], "jd.docx")] } });
        expect((await screen.findByRole("alert")).textContent).toBe(
            "jd.docx isn't a PDF, CSV or text file. Attach a PDF, a .csv, a .txt or a .md file.",
        );
        expect(api.calls.some((c) => c.path === "/api/files")).toBe(false);
        fireEvent.click(screen.getByRole("button", { name: "Remove jd.docx" }));
        expect(screen.queryByRole("alert")).toBeNull();
    });

    it("says so when the search can't be created", async () => {
        setup(
            routes({
                "POST /api/searches": {
                    status: 503,
                    body: { detail: { code: "database_unavailable", message: "x" } },
                },
            }),
        );
        open("/new");
        const box = await screen.findByLabelText("Job description");
        fireEvent.change(box, { target: { value: "A role" } });
        fireEvent.keyDown(box, { key: "Enter" });
        expect((await screen.findByRole("alert")).textContent).toBe(
            "Parley can't reach its database right now. Try again in a minute.",
        );
        expect(window.location.pathname).toBe("/new");
    });
});
