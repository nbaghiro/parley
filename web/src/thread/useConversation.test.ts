import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Turn } from "@/lib/api/conversation";
import { failure, fakeApi } from "@/test/fakeApi";

import { useConversation } from "./useConversation";

function turn(id: string, minute: number, speaker: Turn["speaker"] = "parley"): Turn {
    return {
        id,
        search_id: "s1",
        speaker,
        kind: "message",
        body: `Turn ${id}`,
        cards: [],
        attachments: [],
        created_at: `2026-11-27T10:${String(minute).padStart(2, "0")}:00Z`,
    };
}

let restore: () => void = () => undefined;
/** Wait on real timers until `done` holds, for tests that fake setInterval (which waitFor
    polls on). */
async function until(done: () => boolean): Promise<void> {
    for (let waited = 0; !done(); waited += 5) {
        if (waited > 2000) throw new Error("timed out");
        await act(() => new Promise((resolve) => setTimeout(resolve, 5)));
    }
}
afterEach(() => {
    restore();
});

describe("useConversation", () => {
    it("keeps the older pages already loaded when a send reads the thread again", async () => {
        const older = [turn("t1", 1), turn("t2", 2)];
        let latest = [turn("t3", 3), turn("t4", 4)];
        const api = fakeApi({
            "GET /api/turns": (_body, url) =>
                url.searchParams.get("before") === "c-latest"
                    ? { body: { turns: older, before: null } }
                    : { body: { turns: latest, before: "c-latest" } },
            "POST /api/chat": () => {
                latest = [turn("t4", 4), turn("t5", 5, "you"), turn("t6", 6)];
                return {
                    raw: 'event: message\ndata: {"id":"t6","speaker":"parley"}\n\nevent: done\ndata: {"id":"t6"}\n\n',
                };
            },
        });
        restore = api.restore;

        const { result } = renderHook(() => useConversation("s1"));
        await waitFor(() => {
            expect(result.current.state.status).toBe("ready");
        });
        await act(() => result.current.loadEarlier());
        expect(result.current.state.turns.map((t) => t.id)).toEqual(["t1", "t2", "t3", "t4"]);
        expect(result.current.state.hasEarlier).toBe(false);

        await act(() => result.current.send("Turn t5"));

        expect(result.current.state.turns.map((t) => t.id)).toEqual([
            "t1",
            "t2",
            "t3",
            "t4",
            "t5",
            "t6",
        ]);
        expect(result.current.state.hasEarlier).toBe(false);
    });

    it("keeps polling after the read that follows a reply fails, and lets the stored turns replace the reply", async () => {
        let latest = [turn("t1", 1)];
        let failNext = false;
        const api = fakeApi({
            "GET /api/turns": () => {
                if (!failNext) return { body: { turns: latest, before: null } };
                failNext = false;
                return failure(500);
            },
            "POST /api/chat": () => {
                latest = [turn("t1", 1), turn("t2", 2, "you"), turn("t3", 3)];
                failNext = true;
                return {
                    raw: 'event: message\ndata: {"id":"t3","speaker":"parley"}\n\nevent: text\ndata: {"delta":"Hi"}\n\nevent: done\ndata: {"id":"t3"}\n\n',
                };
            },
        });
        restore = api.restore;
        // Polls run only when the test moves the clock, so none can stand in before it looks.
        vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
        try {
            const { result } = renderHook(() => useConversation("s1", { pollMs: 20 }));
            await until(() => result.current.state.status === "ready");
            await act(() => result.current.send("Turn t2"));
            expect(result.current.state.sending).toBe(false);
            expect(result.current.state.outgoing?.body).toBe("Turn t2");

            vi.advanceTimersByTime(20);
            await until(() => result.current.state.outgoing === null);
            expect(result.current.state.turns.map((t) => t.id)).toEqual(["t1", "t2", "t3"]);
            expect(result.current.state.reply).toBeNull();
        } finally {
            vi.useRealTimers();
        }
    });

    it("fills in a Parley turn that was still being written when the thread was read", async () => {
        let latest = [turn("t1", 1, "you"), { ...turn("t2", 2), body: "" }];
        const api = fakeApi({
            "GET /api/turns": () => ({ body: { turns: latest, before: null } }),
        });
        restore = api.restore;
        const arrived: string[] = [];

        const { result } = renderHook(() =>
            useConversation("s1", {
                pollMs: 20,
                onArrived: (turns) => arrived.push(...turns.map((t) => t.id)),
            }),
        );
        await waitFor(() => {
            expect(result.current.state.status).toBe("ready");
        });
        expect(result.current.state.turns.map((t) => t.body)).toEqual(["Turn t1", ""]);

        latest = [
            turn("t1", 1, "you"),
            { ...turn("t2", 2), cards: [{ type: "plan", ref: "search:s1" }] },
        ];
        await waitFor(() => {
            expect(result.current.state.turns.map((t) => t.body)).toEqual(["Turn t1", "Turn t2"]);
        });
        expect(result.current.state.turns[1]?.cards).toEqual([{ type: "plan", ref: "search:s1" }]);
        expect(arrived).toEqual(["t2"]);
    });

    it("reports a turn that filled in once, even when the next poll lands before the screen catches up", async () => {
        let latest = [turn("t1", 1, "you"), { ...turn("t2", 2), body: "" }];
        let reads = 0;
        const api = fakeApi({
            "GET /api/turns": () => {
                reads++;
                return { body: { turns: latest, before: null } };
            },
        });
        restore = api.restore;
        const arrived: string[] = [];
        vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
        try {
            const { result } = renderHook(() =>
                useConversation("s1", {
                    pollMs: 20,
                    onArrived: (turns) => arrived.push(...turns.map((t) => t.id)),
                }),
            );
            await until(() => result.current.state.status === "ready");
            latest = [turn("t1", 1, "you"), turn("t2", 2)];
            // Two polls back to back, settling only microtasks, so React hasn't rendered the
            // first one's turns when the second compares against what's shown.
            for (const expected of [2, 3]) {
                vi.advanceTimersByTime(20);
                while (reads < expected) await Promise.resolve();
                for (let i = 0; i < 50; i++) await Promise.resolve();
            }
            await until(() => result.current.state.turns[1]?.body === "Turn t2");
            expect(arrived).toEqual(["t2"]);
        } finally {
            vi.useRealTimers();
        }
    });
});
