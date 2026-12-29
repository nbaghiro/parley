import {
    act as flush,
    cleanup,
    fireEvent,
    render,
    screen,
    waitFor,
    within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/App";
import type { Schema } from "@/lib/api/client";
import { cardStore } from "@/lib/cards";
import { resetSearches } from "@/lib/searches";
import { fixtureOf, fixturePerson } from "@/test/cards";
import {
    AVERY,
    failure,
    fakeApi,
    routes,
    type FakeHandler,
    type FakeReply,
    type FakeRoute,
} from "@/test/fakeApi";
import { fakeDevAuth } from "@/test/fakeAuth";
import { must } from "@/test/must";

let restore: (() => void) | undefined;
let undo: (() => void) | undefined;

const PERSON: Schema<"PersonDetail"> = {
    id: "p1",
    name: "Maya Okafor",
    profile: {
        title: "Staff Engineer",
        company: "Lumen Pay",
        location: "Toronto",
        years: 9,
        summary: "",
        skills: [],
        career: [],
    },
    origin: {
        kind: "pdl",
        provider_id: null,
        key_owner: "recruiter",
        fetched_at: "2026-11-18T10:00:00Z",
        file: null,
        basis: "legitimate_interest",
    },
    reach: {
        email: "maya@lumen.example",
        email_status: "verified",
        emails: [{ email: "maya@lumen.example", kind: "work", status: "verified" }],
        linkedin: null,
    },
    do_not_contact: null,
    do_not_contact_at: null,
    last_contacted_at: null,
    created_at: "2026-11-18T10:00:00Z",
    candidates: [],
};

function start(
    path: string,
    cards: FakeRoute<"GET /api/cards">,
    act?: FakeHandler<"POST /api/act">,
    timeline: FakeRoute<"GET /api/people/p1/timeline"> = { body: [] },
    person = PERSON,
) {
    const api = fakeApi(
        {
            "GET /api/me": { body: AVERY },
            "GET /api/searches": { body: [] },
            "GET /api/people/p1": { body: person },
            "GET /api/people/p1/timeline": timeline,
            "GET /api/cards": cards,
        },
        ...(act ? [routes({ "POST /api/act": act })] : []),
    );
    restore = api.restore;
    undo = fakeDevAuth({ signedIn: true }).restore;
    window.history.replaceState(null, "", path);
    render(<App />);
    return api.calls;
}

beforeEach(() => {
    resetSearches();
    cardStore.reset();
    localStorage.clear();
});

afterEach(() => {
    cleanup();
    restore?.();
    undo?.();
    window.history.replaceState(null, "", "/");
});

const maya = (): Schema<"PersonCard"> => ({
    ...fixturePerson("fixture-maya"),
    key: "person:candidate:c1",
    ref: "candidate:c1",
    candidate_id: "c1",
    person_id: "p1",
    search_id: "s1",
    search_title: "Payments",
});

function message(
    over: Pick<Schema<"MessageOut">, "id" | "status"> & Partial<Schema<"MessageOut">>,
): Schema<"MessageOut"> {
    return {
        candidate_id: "c1",
        search_id: "s1",
        channel: "email",
        direction: "out",
        author: "parley",
        key: null,
        intent: null,
        subject: null,
        body: "",
        due_at: null,
        sent_at: null,
        created_at: "2026-11-18T10:00:00Z",
        ...over,
    };
}

const DRAFT = {
    ...fixtureOf("Draft, intro email", "draft"),
    key: "draft:message:m2",
    ref: "message:m2",
};

/** The cards the sheet asks for: the draft, Maya contacted, and no reply. */
const SHEET_CARDS: FakeHandler<"GET /api/cards"> = (_body, url) => ({
    body: url.searchParams.getAll("ref").map((ref) =>
        ref.startsWith("draft:")
            ? DRAFT
            : ref.startsWith("reply:")
              ? {
                    type: "unavailable",
                    key: ref,
                    ref: ref.slice(6),
                    card_type: "reply",
                    reason: "not_found",
                    message: "",
                }
              : { ...maya(), stage: "contacted", proposed: false },
    ),
});

const APPROVE_DRAFT: FakeHandler<"POST /api/act"> = (body) => ({
    body: {
        ...DRAFT,
        status: "approved",
        due_at: new Date(Date.now() + 3600_000).toISOString(),
        ref: body.ref.slice(6),
    },
});

describe("the person sheet", () => {
    it("opens from ?candidate=, approves, and closes with Escape", async () => {
        const calls = start("/settings?candidate=c1", { body: [maya()] }, () => ({
            body: { ...maya(), stage: "approved", proposed: false },
        }));
        const sheet = await screen.findByRole("dialog", { name: "Person" });
        expect(
            await within(sheet).findByRole("heading", { name: "Maya Okafor", level: 2 }),
        ).toBeTruthy();
        expect(calls.find((c) => c.path === "/api/cards")).toBeTruthy();

        fireEvent.click(within(sheet).getByRole("button", { name: "Approve" }));
        await within(sheet).findByText("Approved Maya Okafor.");
        expect(calls.find((c) => c.path === "/api/act")?.body).toEqual({
            verb: "approve",
            ref: "person:candidate:c1",
            args: {},
        });
        expect(within(sheet).getByText("Approved", { selector: "span" })).toBeTruthy();

        fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
        await waitFor(() => {
            expect(screen.queryByRole("dialog")).toBeNull();
        });
        expect(window.location.search).toBe("");
    });

    it("says when the person can't be found, and offers Try again when loading fails", async () => {
        start("/settings?candidate=gone", {
            body: [
                {
                    type: "unavailable",
                    key: "person:candidate:gone",
                    ref: "candidate:gone",
                    card_type: "person",
                    reason: "not_found",
                    message: "This item couldn't be found. It may have been deleted.",
                },
            ],
        });
        const sheet = await screen.findByRole("dialog", { name: "Person" });
        expect(
            await within(sheet).findByText(
                "This item couldn't be found. It may have been deleted.",
            ),
        ).toBeTruthy();
        fireEvent.click(within(sheet).getByRole("button", { name: "Close" }));
        await waitFor(() => {
            expect(screen.queryByRole("dialog")).toBeNull();
        });
        cleanup();
        restore?.();
        undo?.();
        cardStore.reset();

        let fail = true;
        start("/settings?candidate=c1", () =>
            fail ? failure(500, { detail: "boom" }) : { body: [maya()] },
        );
        const again = await screen.findByRole("dialog", { name: "Person" });
        const retry = await within(again).findByRole("button", { name: "Try again" });
        fail = false;
        fireEvent.click(retry);
        expect(
            await within(again).findByRole("heading", { name: "Maya Okafor", level: 2 }),
        ).toBeTruthy();
    });

    it("shows one timeline across searches, the other searches, and approves a waiting draft", async () => {
        const timeline = [
            {
                search_title: "Payments",
                message: message({
                    id: "m1",
                    status: "sent",
                    subject: "First note",
                    sent_at: "2026-11-18T10:00:00Z",
                }),
            },
            {
                search_title: "Payments",
                message: message({
                    id: "r1",
                    direction: "in",
                    author: null,
                    status: "received",
                    body: "Tell me more",
                    created_at: "2026-11-19T10:00:00Z",
                }),
            },
            {
                search_title: "Payments",
                message: message({
                    id: "m2",
                    status: "draft",
                    subject: "Ledger work at Northwind",
                    created_at: "2026-11-20T10:00:00Z",
                }),
            },
            {
                search_title: "Platform Lead",
                message: message({
                    id: "m0",
                    candidate_id: "c9",
                    search_id: "s9",
                    status: "sent",
                    subject: "Platform role",
                    sent_at: "2026-10-02T10:00:00Z",
                }),
            },
        ];
        const other: Schema<"PersonCard"> = {
            ...maya(),
            candidate_id: "c9",
            search_id: "s9",
            search_title: "Platform Lead",
            stage: "declined",
            next_step_line: "",
        };
        const calls = start(
            "/settings?candidate=c1",
            SHEET_CARDS,
            APPROVE_DRAFT,
            { body: timeline },
            { ...PERSON, candidates: [{ ...maya(), candidate_id: "c1" }, other] },
        );
        const sheet = await screen.findByRole("dialog", { name: "Person" });
        const card = await within(sheet).findByRole("region", {
            name: "Intro email to Maya Okafor",
        });
        const rows = within(sheet).getByRole("list", { name: "Sent, received and scheduled" });
        expect(
            within(rows)
                .getAllByRole("listitem")
                .map((li) => li.getAttribute("data-status")),
        ).toEqual(["sent", "sent", "received", "draft"]);
        expect(within(rows).getByText(/Platform role/)).toBeTruthy();
        expect(within(rows).getByText("Maya")).toBeTruthy();
        expect(within(sheet).getByRole("region", { name: "Other searches" }).textContent).toContain(
            "Platform Lead",
        );

        // Escape while editing the draft closes the editor, not the sheet.
        fireEvent.keyDown(card, { key: "e" });
        const box = within(card).getByLabelText("Message");
        fireEvent.keyDown(box, { key: "Escape" });
        await waitFor(() => {
            expect(within(card).queryByRole("form", { name: "Edit draft" })).toBeNull();
        });
        expect(screen.getByRole("dialog", { name: "Person" })).toBeTruthy();

        // A in the sheet approves the draft that has focus, not the person.
        card.focus();
        fireEvent.keyDown(card, { key: "a" });
        await waitFor(() => {
            expect(calls.find((c) => c.path === "/api/act")?.body).toEqual({
                verb: "approve",
                ref: "draft:message:m2",
                args: {},
            });
        });
        await waitFor(() => {
            expect(within(card).getByTestId("draft-status").textContent).toMatch(
                /^Approved\. Sends /,
            );
        });
    });

    it("ignores a timeline read that was already on its way when a draft was approved", async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        try {
            const timeline = (status: Schema<"MessageOut">["status"]) => [
                {
                    search_title: "Payments",
                    message: message({ id: "m2", status, subject: "Ledger work at Northwind" }),
                },
            ];
            let reads = 0;
            let answerPoll: ((reply: FakeReply<"GET /api/people/p1/timeline">) => void) | undefined;
            start("/settings?candidate=c1", SHEET_CARDS, APPROVE_DRAFT, () => {
                reads += 1;
                if (reads === 1) return { body: timeline("draft") };
                if (reads === 2) {
                    return new Promise<FakeReply<"GET /api/people/p1/timeline">>((resolve) => {
                        answerPoll = resolve;
                    });
                }
                return { body: timeline("approved") };
            });
            const sheet = await screen.findByRole("dialog", { name: "Person" });
            const card = await within(sheet).findByRole("region", {
                name: "Intro email to Maya Okafor",
            });
            await flush(async () => {
                await vi.advanceTimersByTimeAsync(5000);
            });
            expect(reads).toBe(2);

            card.focus();
            fireEvent.keyDown(card, { key: "a" });
            const statuses = () =>
                within(within(sheet).getByRole("list", { name: "Sent, received and scheduled" }))
                    .getAllByRole("listitem")
                    .map((li) => li.getAttribute("data-status"));
            await waitFor(() => {
                expect(statuses()).toEqual(["approved"]);
            });

            await flush(async () => {
                must(answerPoll)({ body: timeline("draft") });
                await vi.advanceTimersByTimeAsync(50);
            });
            expect(statuses()).toEqual(["approved"]);
        } finally {
            vi.useRealTimers();
        }
    });

    it("says when there's nothing drafted for this person yet", async () => {
        start("/settings?candidate=c1", { body: [maya()] });
        const sheet = await screen.findByRole("dialog", { name: "Person" });
        expect(
            await within(sheet).findByText(
                "Nothing drafted or sent yet. Parley drafts an intro once they're approved.",
            ),
        ).toBeTruthy();
    });

    it("adds a reply sent on LinkedIn", async () => {
        const calls = start(
            "/settings?candidate=c1",
            { body: [{ ...maya(), stage: "contacted", can_log_reply: true }] },
            () => ({ body: { ...maya(), stage: "replied" } }),
        );
        const sheet = await screen.findByRole("dialog", { name: "Person" });
        fireEvent.click(
            await within(sheet).findByRole("button", { name: "Add a reply from LinkedIn" }),
        );
        fireEvent.change(within(sheet).getByLabelText("What Maya wrote on LinkedIn"), {
            target: { value: "Happy to talk next week." },
        });
        fireEvent.click(within(sheet).getByRole("button", { name: "Add reply" }));
        await waitFor(() => {
            expect(calls.find((c) => c.path === "/api/act")?.body).toEqual({
                verb: "log_reply",
                ref: "person:candidate:c1",
                args: { body: "Happy to talk next week." },
            });
        });
        expect(
            await within(sheet).findByText(
                "Added. Their follow-ups have stopped, and Parley is reading the reply.",
            ),
        ).toBeTruthy();
    });
});
