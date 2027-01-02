import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/App";
import type { Schema } from "@/lib/api/client";
import { cardStore } from "@/lib/cards";
import { resetSearches } from "@/lib/searches";
import { AVERY, failure, fakeApi, type FakeHandler } from "@/test/fakeApi";
import { fakeDevAuth } from "@/test/fakeAuth";
import { must } from "@/test/helpers";

let restore: (() => void)[] = [];

beforeEach(() => {
    resetSearches();
    cardStore.reset();
    restore.push(fakeDevAuth({ signedIn: true }).restore);
});

afterEach(() => {
    cleanup();
    restore.forEach((r) => {
        r();
    });
    restore = [];
    window.history.replaceState(null, "", "/");
});

type PeopleRow = Schema<"PeopleRow">;

const row = (
    id: string,
    name: string,
    stage: PeopleRow["stage"],
    over: Partial<PeopleRow> = {},
): PeopleRow => ({
    candidate_id: id,
    person_id: `p-${id}`,
    name,
    title: "Staff Engineer",
    company: "Lumen Pay",
    location: "Toronto",
    search_id: "s1",
    search_title: "Payments",
    search_status: "running",
    stage,
    fit: 90,
    next_step: null,
    next_step_line: "",
    paused: false,
    handoff_waiting: false,
    do_not_contact: null,
    card_key: `person:candidate:${id}`,
    created_at: "2026-11-28T10:00:00Z",
    ...over,
});

const COUNTS = {
    new: 1,
    approved: 0,
    contacted: 1,
    replied: 0,
    interested: 0,
    handed_off: 0,
    skipped: 0,
    declined: 0,
};

function start(people: FakeHandler<"GET /api/people">, path = "/people") {
    const api = fakeApi({
        "GET /api/me": { body: AVERY },
        "GET /api/searches": { body: [] },
        "GET /api/people": people,
        "GET /api/cards": { body: [] },
        "GET /api/people/p-c2": failure(404, {
            detail: { code: "not_found", message: "Not found." },
        }),
    });
    restore.push(api.restore);
    window.history.replaceState(null, "", path);
    render(<App />);
    return api.calls;
}

describe("People", () => {
    it("finds people by name and says when no one matches", async () => {
        const calls = start((_body, url) => ({
            body: {
                people: url.searchParams.get("q") ? [] : [row("c1", "Maya Okafor", "new")],
                counts: COUNTS,
                everyone: 2,
                total: 1,
                before: null,
            },
        }));
        await screen.findByText("Maya Okafor");
        fireEvent.change(screen.getByLabelText("Find a person by name"), {
            target: { value: "Zed" },
        });
        expect(await screen.findByText('No one matches "Zed".')).toBeTruthy();
        expect(calls.some((c) => c.url.includes("q=Zed"))).toBe(true);
    });

    it("keeps the stage counts on the tabs while the next stage loads", async () => {
        let hold: (() => void) | undefined;
        start((_body, url) => {
            const page = {
                body: {
                    people: [row("c1", "Maya Okafor", "new")],
                    counts: COUNTS,
                    everyone: 2,
                    total: 2,
                    before: null,
                },
            };
            if (!url.searchParams.get("stage")) return page;
            return new Promise((resolve) => {
                hold = () => {
                    resolve(page);
                };
            });
        });
        await screen.findByText("Maya Okafor");
        const tabs = () =>
            within(screen.getByRole("tablist", { name: "Stages" }))
                .getAllByRole("tab")
                .map((t) => t.textContent);
        const before = tabs();
        expect(before).toContain("Everyone2");
        expect(before).toContain("Contacted1");

        fireEvent.click(screen.getByRole("tab", { name: /^Contacted/ }));
        expect(await screen.findByLabelText("Loading people")).toBeTruthy();
        expect(tabs()).toEqual(before);
        await act(async () => {
            must(hold)();
            await Promise.resolve();
        });
        await screen.findByText("Maya Okafor");
    });

    it("keeps the older people it paged in when the list is read again", async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        try {
            const maya = row("c1", "Maya Okafor", "new", { created_at: "2026-11-28T10:00:00Z" });
            const daniel = row("c3", "Daniel Reyes", "new", { created_at: "2026-11-27T10:00:00Z" });
            const priya = row("c0", "Priya Raman", "new", { created_at: "2026-11-29T10:00:00Z" });
            let first = [maya];
            start((_body, url) => ({
                body: url.searchParams.get("before")
                    ? { people: [daniel], counts: COUNTS, everyone: 2, total: 3, before: null }
                    : { people: first, counts: COUNTS, everyone: 2, total: 3, before: "c1" },
            }));
            fireEvent.click(await screen.findByRole("button", { name: "Show more" }));
            await screen.findByText("Daniel Reyes");

            first = [priya, maya];
            await act(async () => {
                await vi.advanceTimersByTimeAsync(20_000);
            });
            await screen.findByText("Priya Raman");
            const names = within(screen.getByRole("list", { name: "People" }))
                .getAllByRole("listitem")
                .map((li) => li.querySelector("b")?.textContent);
            expect(names).toEqual(["Priya Raman", "Maya Okafor", "Daniel Reyes"]);
            expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
        } finally {
            vi.useRealTimers();
        }
    });
});
