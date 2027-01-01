import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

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

        const { result } = renderHook(() => useConversation("s1", { pollMs: 20 }));
        await waitFor(() => {
            expect(result.current.state.status).toBe("ready");
        });
        await act(() => result.current.send("Turn t2"));
        expect(result.current.state.sending).toBe(false);
        expect(result.current.state.outgoing?.body).toBe("Turn t2");

        await waitFor(() => {
            expect(result.current.state.outgoing).toBeNull();
        });
        expect(result.current.state.turns.map((t) => t.id)).toEqual(["t1", "t2", "t3"]);
        expect(result.current.state.reply).toBeNull();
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
});
