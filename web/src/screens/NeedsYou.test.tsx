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
import type { CardOf, CardOut } from "@/lib/api/conversation";
import { cardStore } from "@/lib/cards";
import { navigate } from "@/lib/router";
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

const REPLY = {
    ...fixtureOf("Reply, with an answer drafted", "reply"),
    ref: "message:r1",
    key: "reply:message:r1",
};
const DRAFT = {
    ...fixtureOf("Draft, intro email", "draft"),
    ref: "message:d1",
    key: "draft:message:d1",
};
const PEOPLE = {
    ...fixtureOf("People, proposed", "people"),
    ref: "search:s1:proposed",
    key: "people:search:s1:proposed",
};
const person = (id: string, over: Partial<CardOf<"person">> = {}): CardOf<"person"> => ({
    ...fixturePerson(id),
    ref: `candidate:${id}`,
    key: `person:candidate:${id}`,
    ...over,
});
const MAYA = person("fixture-maya");
const DANIEL = person("fixture-daniel");

function start(
    needs: FakeRoute<"GET /api/needs">,
    act?: FakeHandler<"POST /api/act">,
    path = "/needs",
) {
    const cards: CardOut[] = [REPLY, DRAFT, PEOPLE, MAYA, DANIEL];
    const api = fakeApi(
        {
            "GET /api/me": { body: AVERY },
            "GET /api/searches": {
                body: [
                    {
                        id: "s1",
                        title: "Senior Backend Engineer, Payments",
                        status: "running",
                        needs: 3,
                        status_line: "Running",
                    },
                ],
            },
            "GET /api/needs": needs,
            "POST /api/decisions/resolve": (body) => ({
                body: { resolved: body.decision_ids.length, decisions: [] },
            }),
            "GET /api/cards": (_body, url) => ({
                body: url.searchParams
                    .getAll("ref")
                    .flatMap((ref) => cards.filter((c) => c.key === ref)),
            }),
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

/* The shape GET /api/needs answers with (api/app/routes/needs.py): groups of cards in order of
   urgency, each with its decision and its data. */
const TITLE = "Senior Backend Engineer, Payments";
const item = (card: CardOut, decision: string | null): Schema<"NeedItem"> => ({
    key: card.key,
    type: card.type,
    ref: card.ref,
    decision_id: decision,
    search_id: "s1",
    search_title: TITLE,
    data: card,
});
const GROUPS: Schema<"Needs"> = {
    total: 4,
    groups: [
        { key: "handoffs", label: "Handed to you", count: 0, items: [] },
        { key: "replies", label: "Replies", count: 1, items: [item(REPLY, "d-reply")] },
        { key: "drafts", label: "Messages to approve", count: 1, items: [item(DRAFT, "d-draft")] },
        {
            key: "people",
            label: "People to review",
            count: 2,
            items: [item(MAYA, "d-maya"), item(DANIEL, "d-daniel")],
        },
        { key: "proposals", label: "Suggestions", count: 0, items: [] },
        { key: "connections", label: "Connections", count: 0, items: [] },
    ],
};

describe("Needs you", () => {
    it("opens on the tab the needs card's Open asked for, even when nothing of that kind waits", async () => {
        start({ body: GROUPS }, undefined, "/needs?tab=drafts");
        await screen.findByRole("region", { name: "Intro email to Maya Okafor" });
        const tabs = screen.getByRole("tablist", { name: "Kinds" });
        expect(
            within(tabs)
                .getByRole("tab", { name: /Messages/ })
                .getAttribute("aria-selected"),
        ).toBe("true");
        expect(document.querySelectorAll("[data-review-item]")).toHaveLength(1);
        cleanup();
        restore?.();
        undo?.();

        start({ body: GROUPS }, undefined, "/needs?tab=connections");
        const connections = await screen.findByRole("tab", { name: /Connections/ });
        expect(connections.getAttribute("aria-selected")).toBe("true");
        expect(await screen.findByText("Nothing in connections right now.")).toBeTruthy();
    });

    it("follows the tab in the address when a link changes it while the page is open", async () => {
        start({ body: GROUPS }, undefined, "/needs?tab=drafts");
        expect(
            (await screen.findByRole("tab", { name: /Messages/ })).getAttribute("aria-selected"),
        ).toBe("true");
        flush(() => {
            navigate("/needs?tab=people");
        });
        await waitFor(() => {
            expect(screen.getByRole("tab", { name: /People/ }).getAttribute("aria-selected")).toBe(
                "true",
            );
        });
        expect(screen.getByRole("tab", { name: /Messages/ }).getAttribute("aria-selected")).toBe(
            "false",
        );
    });

    it("ignores a refresh that was already on its way when people were approved", async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        try {
            const AFTER = {
                ...GROUPS,
                total: 2,
                groups: GROUPS.groups.map((g) =>
                    g.key === "people" ? { ...g, count: 0, items: [] } : g,
                ),
            };
            let reads = 0;
            let answerPoll: ((reply: FakeReply<"GET /api/needs">) => void) | undefined;
            start(() => {
                reads += 1;
                if (reads === 1) return { body: GROUPS };
                if (reads === 2) {
                    return new Promise<FakeReply<"GET /api/needs">>((resolve) => {
                        answerPoll = resolve;
                    });
                }
                return { body: AFTER };
            });
            const approve = await screen.findByRole("button", { name: /Approve all 2/ });
            await flush(async () => {
                await vi.advanceTimersByTimeAsync(15_000);
            });
            expect(reads).toBe(2);
            fireEvent.click(approve);
            await waitFor(() => {
                expect(screen.getByTestId("needs-progress").textContent).toBe("2 of 4 cleared");
            });

            await flush(async () => {
                must(answerPoll)({ body: GROUPS });
                await Promise.resolve();
            });
            expect(screen.getByTestId("needs-progress").textContent).toBe("2 of 4 cleared");
        } finally {
            vi.useRealTimers();
        }
    });

    it("stacks what's waiting with tabs, progress and the search each belongs to", async () => {
        start({ body: GROUPS });
        expect(await screen.findByRole("heading", { name: "Needs you", level: 1 })).toBeTruthy();
        await screen.findByRole("region", { name: "Fatima Haddad replied" });
        const tabs = screen.getByRole("tablist", { name: "Kinds" });
        expect(
            within(tabs)
                .getAllByRole("tab")
                .map((t) => t.textContent),
        ).toEqual(["All4", "Replies1", "Messages1", "People2"]);
        expect(screen.getByTestId("needs-progress").textContent).toBe("0 of 4 cleared");
        // Replies come first.
        const items = document.querySelectorAll<HTMLElement>("[data-review-item]");
        expect(must(items[0]).getAttribute("data-review-item")).toBe("reply:message:r1");
        expect(within(must(items[0])).getByRole("link", { name: TITLE })).toBeTruthy();

        fireEvent.click(within(tabs).getByRole("tab", { name: /Messages/ }));
        await waitFor(() => {
            expect(document.querySelectorAll("[data-review-item]")).toHaveLength(1);
        });
        expect(screen.getByRole("region", { name: "Intro email to Maya Okafor" })).toBeTruthy();
    });

    it("approves the focused person on a people card with A", async () => {
        const calls = start(
            {
                body: {
                    total: 1,
                    groups: [
                        {
                            key: "people",
                            label: "People to review",
                            count: 1,
                            items: [item(PEOPLE, null)],
                        },
                    ],
                },
            },
            () => ({ body: PEOPLE }),
        );
        await screen.findByRole("region", { name: "6 proposed people" });
        fireEvent.keyDown(document.body, { key: "j" });
        expect(document.activeElement?.getAttribute("data-row")).toBe("fixture-maya");
        fireEvent.keyDown(must(document.activeElement), { key: "a" });
        await waitFor(() => {
            expect(calls.find((c) => c.path === "/api/act")?.body).toEqual({
                verb: "approve",
                ref: "people:search:s1:proposed",
                args: { candidate_ids: ["fixture-maya"] },
            });
        });
    });

    it("hands A to the first card when nothing has focus", async () => {
        const calls = start({ body: GROUPS }, () => ({ body: REPLY }));
        await screen.findByRole("region", { name: "Fatima Haddad replied" });
        flush(() => {
            fireEvent.keyDown(document.body, { key: "a" });
        });
        await waitFor(() => {
            expect(calls.find((c) => c.path === "/api/act")?.body).toMatchObject({
                verb: "send_answer",
            });
        });
    });

    it("says when nothing needs you", async () => {
        start({ body: { total: 0, groups: [] } });
        expect(await screen.findByText("Nothing needs you right now.")).toBeTruthy();
        expect(screen.getByRole("link", { name: "Go to Today" })).toBeTruthy();
    });

    it("says when the list can't be loaded, and tries again", async () => {
        let fail = true;
        start(() => (fail ? failure(500, { detail: "boom" }) : { body: GROUPS }));
        const retry = await screen.findByRole("button", { name: "Try again" });
        expect(screen.getByRole("alert")).toBeTruthy();
        fail = false;
        fireEvent.click(retry);
        expect(await screen.findByRole("region", { name: "Fatima Haddad replied" })).toBeTruthy();
    });

    it("puts hand-offs first and shows a failed connection with its fix", async () => {
        const tomas = person("fixture-tomas", {
            stage: "handed_off",
            can_resolve: true,
            handoff_why: "Interested, asked for a call next week",
        });
        const gmail: CardOf<"connection"> = {
            type: "connection",
            ref: "connection:gmail",
            key: "connection:connection:gmail",
            provider: "gmail",
            name: "Gmail",
            handle: "avery@example.com",
            status: "failed",
            failure: "Google stopped accepting Parley's access.",
            checked_at: null,
        };
        start({
            body: {
                total: 3,
                groups: [
                    {
                        key: "handoffs",
                        label: "Handed to you",
                        count: 1,
                        items: [item(tomas, "d-tomas")],
                    },
                    { key: "replies", label: "Replies", count: 1, items: [item(REPLY, "d-reply")] },
                    {
                        key: "connections",
                        label: "Connections",
                        count: 1,
                        items: [{ ...item(gmail, null), search_id: null, search_title: "" }],
                    },
                ],
            },
        });
        await screen.findByRole("region", { name: "Fatima Haddad replied" });
        const items = [...document.querySelectorAll("[data-review-item]")].map((el) =>
            el.getAttribute("data-review-item"),
        );
        expect(items).toEqual([
            "person:candidate:fixture-tomas",
            "reply:message:r1",
            "connection:connection:gmail",
        ]);
        expect(
            screen.getByText("Handed over: Interested, asked for a call next week"),
        ).toBeTruthy();
        expect(screen.getByRole("button", { name: "Reconnect Gmail" })).toBeTruthy();
    });
});
