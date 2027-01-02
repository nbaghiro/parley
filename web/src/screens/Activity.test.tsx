import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/App";
import { mergeNewer } from "@/lib/api/activity";
import type { Schema } from "@/lib/api/client";
import { resetSearches } from "@/lib/searches";
import { AVERY, fakeApi, type FakeHandler, type FakeReply } from "@/test/fakeApi";
import { fakeDevAuth } from "@/test/fakeAuth";
import { freezeClock, must } from "@/test/helpers";

let restore: (() => void)[] = [];

beforeEach(() => {
    freezeClock();
    resetSearches();
    restore.push(fakeDevAuth({ signedIn: true }).restore);
});

afterEach(() => {
    cleanup();
    for (const r of restore) r();
    restore = [];
    vi.useRealTimers();
    window.history.replaceState(null, "", "/");
});

const entry = (
    id: string,
    actor: string,
    text: string,
    at: string,
    over: Partial<Schema<"ActivityEntry">> = {},
): Schema<"ActivityEntry"> => ({
    id,
    actor,
    who: actor === "you" ? "You" : "Parley",
    verb: "message.sent",
    text,
    why: null,
    data: {},
    run_id: null,
    search_id: "s1",
    candidate_id: null,
    created_at: at,
    ...over,
});

function start(activity: FakeHandler<"GET /api/activity">) {
    const api = fakeApi({
        "GET /api/me": { body: AVERY },
        "GET /api/searches": {
            body: [
                {
                    id: "s1",
                    title: "Payments",
                    status: "running",
                    needs: 0,
                    status_line: "Running",
                },
            ],
        },
        "GET /api/activity": activity,
        "GET /api/cards": { body: [] },
    });
    restore.push(api.restore);
    window.history.replaceState(null, "", "/activity");
    render(<App />);
    return api.calls;
}

describe("Activity", () => {
    it("says when there's nothing yet", async () => {
        start(() => ({ body: { entries: [], before: null } }));
        expect(await screen.findByText(/^Nothing yet\./)).toBeTruthy();
    });

    it("keeps what a refresh brought in while older rows were loading", async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        let answerOlder: ((reply: FakeReply<"GET /api/activity">) => void) | undefined;
        let latest = [entry("a1", "you", "Started Payments", "2026-11-02T10:00:00Z")];
        start((_body, url) =>
            url.searchParams.get("before")
                ? new Promise<FakeReply<"GET /api/activity">>((resolve) => {
                      answerOlder = resolve;
                  })
                : { body: { entries: latest, before: "a1" } },
        );
        fireEvent.click(await screen.findByRole("button", { name: "Show older" }));

        latest = [entry("a2", "parley", "Paused Payments", "2026-11-03T10:00:00Z"), ...latest];
        await act(async () => {
            await vi.advanceTimersByTimeAsync(15_000);
        });
        await screen.findByText("Paused Payments");
        await act(async () => {
            must(answerOlder)({
                body: {
                    entries: [entry("a0", "you", "Created Payments", "2026-11-01T10:00:00Z")],
                    before: null,
                },
            });
            await Promise.resolve();
        });
        await screen.findByText("Created Payments");
        expect(screen.getByText("Paused Payments")).toBeTruthy();
        expect(screen.getByText("Started Payments")).toBeTruthy();
    });

    it("puts newer rows from a fresh read in front, without repeats", () => {
        const a = entry("a", "you", "A", "2026-11-02T10:00:00Z");
        const b = entry("b", "you", "B", "2026-11-03T10:00:00Z");
        expect(mergeNewer([a], [b, a]).map((e) => e.id)).toEqual(["b", "a"]);
    });
});
