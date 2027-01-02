import { describe, expect, it, vi } from "vitest";

import type { CardOf, CardOut } from "@/lib/api/conversation";
import { ApiError } from "@/lib/api/http";
import { fixturePlan } from "@/test/cards";
import { must } from "@/test/helpers";

import { CardStore, changedByReply, refreshWhenShown, relatedTo } from "./cards";

const plan = (status: CardOf<"plan">["status"] = "draft"): CardOut => fixturePlan("s1", { status });

describe("CardStore", () => {
    it("loads every card requested together in one call", async () => {
        const load = vi.fn((keys: readonly string[]) =>
            Promise.resolve(keys.map((key) => ({ ...plan(), key }))),
        );
        const store = new CardStore(load);
        store.request("plan:search:s1");
        store.request("file:file:k1");
        store.request("plan:search:s1");
        expect(store.get("plan:search:s1")).toEqual({ status: "loading" });
        await store.flush();
        expect(load).toHaveBeenCalledTimes(1);
        expect(load).toHaveBeenCalledWith(["plan:search:s1", "file:file:k1"]);
        expect(store.get("file:file:k1").status).toBe("ready");
        // Already loaded: no second request.
        store.request("plan:search:s1");
        await store.flush();
        expect(load).toHaveBeenCalledTimes(1);
    });

    it("marks cards the API left out or couldn't find, and keeps unbuilt types ready to show as a link", async () => {
        const store = new CardStore(() =>
            Promise.resolve([
                {
                    type: "unavailable",
                    ref: "search:gone",
                    key: "plan:search:gone",
                    reason: "not_found",
                    card_type: "plan",
                    message: "This item couldn't be found.",
                },
                {
                    type: "unavailable",
                    ref: "search:s1",
                    key: "people:search:s1",
                    reason: "unsupported",
                    card_type: "people",
                    message: "Not yet.",
                },
            ]),
        );
        store.request("plan:search:gone");
        store.request("people:search:s1");
        store.request("file:file:missing");
        await store.flush();
        expect(store.get("plan:search:gone")).toEqual({
            status: "missing",
            message: "This item couldn't be found.",
        });
        expect(store.get("people:search:s1")).toMatchObject({
            status: "ready",
            card: { type: "unavailable", card_type: "people" },
        });
        expect(store.get("file:file:missing")).toEqual({ status: "missing" });
    });

    it("shows a first load's failure, but keeps a card on screen when a refresh fails", async () => {
        let fail = true;
        const store = new CardStore(() =>
            fail ? Promise.reject(new ApiError(500, "x")) : Promise.resolve([plan()]),
        );
        store.request("plan:search:s1");
        await store.flush();
        expect(store.get("plan:search:s1").status).toBe("failed");
        fail = false;
        store.request("plan:search:s1", true);
        await store.flush();
        expect(store.get("plan:search:s1").status).toBe("ready");
        fail = true;
        store.refresh();
        await store.flush();
        expect(store.get("plan:search:s1").status).toBe("ready");
    });

    it("puts an action's refreshed card in place and tells subscribers", async () => {
        const actor = vi.fn(() => Promise.resolve(plan("running")));
        const store = new CardStore(() => Promise.resolve([plan()]), actor);
        const heard = vi.fn();
        store.subscribe(heard);
        await store.act("plan:search:s1", "start");
        expect(actor).toHaveBeenCalledWith("start", "plan:search:s1", {});
        expect(store.get("plan:search:s1")).toMatchObject({
            status: "ready",
            card: { status: "running" },
        });
        expect(heard).toHaveBeenCalled();
    });

    it("refreshes only the cards picked, and a reset drops a batch already on its way", async () => {
        let release: ((cards: CardOut[]) => void) | undefined;
        const load = vi.fn(
            () =>
                new Promise<CardOut[]>((resolve) => {
                    release = resolve;
                }),
        );
        const store = new CardStore(load);
        store.put(plan());
        store.put({ ...plan(), key: "file:file:k1" });
        store.show("plan:search:s1");
        store.show("file:file:k1");
        store.refresh((key) => key.startsWith("plan:"));
        const flushing = store.flush();
        expect(load).toHaveBeenCalledWith(["plan:search:s1"]);
        store.reset();
        must(release)([plan("running")]);
        await flushing;
        expect(store.get("plan:search:s1")).toEqual({ status: "loading" });
    });

    it("keeps an action's card when a read that started before the action lands after it", async () => {
        let release: ((cards: CardOut[]) => void) | undefined;
        const load = () =>
            new Promise<CardOut[]>((resolve) => {
                release = resolve;
            });
        const store = new CardStore(load, () => Promise.resolve(plan("running")));
        store.request("plan:search:s1");
        const flushing = store.flush();
        await store.act("plan:search:s1", "start");
        must(release)([plan("draft")]);
        await flushing;
        expect(store.get("plan:search:s1")).toMatchObject({
            status: "ready",
            card: { status: "running" },
        });
    });
});

describe("a card another tab changed", () => {
    it.each(["changed", "action_refused"])(
        "reads the card again when an action is refused (%s)",
        async (code) => {
            const load = vi.fn(() => Promise.resolve([plan("running")]));
            const refused = new ApiError(409, { code, message: "Refused." });
            const store = new CardStore(load, () => Promise.reject(refused));
            store.put(plan());
            await expect(store.act("plan:search:s1", "edit_section")).rejects.toBe(refused);
            await store.flush();
            expect(load).toHaveBeenCalledWith(["plan:search:s1"]);
            expect(store.get("plan:search:s1")).toMatchObject({ card: { status: "running" } });
        },
    );

    it("reads the cards on screen again when the tab comes back to the front", async () => {
        const load = vi.fn(() => Promise.resolve([plan("running")]));
        const store = new CardStore(load);
        store.put(plan());
        store.show("plan:search:s1");
        const stop = refreshWhenShown(store);
        window.dispatchEvent(new Event("focus"));
        await store.flush();
        expect(load).toHaveBeenCalledWith(["plan:search:s1"]);
        expect(store.get("plan:search:s1")).toMatchObject({ card: { status: "running" } });
        stop();
        window.dispatchEvent(new Event("focus"));
        await store.flush();
        expect(load).toHaveBeenCalledTimes(1);
    });
});

describe("cards on and off screen", () => {
    const keyed = (key: string): CardOut => ({ ...plan(), key });
    const echo = () =>
        vi.fn((keys: readonly string[]) => Promise.resolve(keys.map((key) => keyed(key))));

    it("reloads only the mounted cards when the tab comes back, and the rest when they mount again", async () => {
        const load = echo();
        const store = new CardStore(load);
        const keys = Array.from({ length: 60 }, (_, i) => `plan:search:s${String(i)}`);
        for (const key of keys) store.put(keyed(key));
        const hidden = store.show(must(keys[3]));
        hidden();
        for (const key of keys.slice(0, 3)) store.show(key);
        const stop = refreshWhenShown(store);
        window.dispatchEvent(new Event("focus"));
        await store.flush();
        stop();
        expect(load).toHaveBeenCalledTimes(1);
        expect(load).toHaveBeenCalledWith(keys.slice(0, 3));
        store.request(must(keys[3]));
        expect(store.get(must(keys[3])).status).toBe("ready");
        await store.flush();
        expect(load).toHaveBeenLastCalledWith([keys[3]]);
        store.request(must(keys[4]));
        store.request(must(keys[4]));
        await store.flush();
        expect(load).toHaveBeenCalledTimes(3);
    });

    it("splits more than 50 cards requested together into batches the API accepts", async () => {
        const load = echo();
        const store = new CardStore(load);
        const keys = Array.from({ length: 60 }, (_, i) => `plan:search:s${String(i)}`);
        for (const key of keys) store.request(key);
        await store.flush();
        expect(load.mock.calls.map(([refs]) => refs.length)).toEqual([50, 10]);
        expect(keys.every((key) => store.get(key).status === "ready")).toBe(true);
    });
});

describe("relatedTo", () => {
    it("links people and person actions to the cards they change", () => {
        expect(relatedTo("people", "person:candidate:c1")).toBe(true);
        expect(relatedTo("person", "people:search:s1:proposed")).toBe(true);
        expect(relatedTo("person", "needs:user:u1")).toBe(true);
        expect(relatedTo("person", "plan:search:s1")).toBe(false);
        expect(relatedTo("plan", "people:search:s1:proposed")).toBe(false);
    });

    it("links draft actions to the person, people and count cards, not to other drafts", () => {
        expect(relatedTo("draft", "person:candidate:c1")).toBe(true);
        expect(relatedTo("draft", "people:search:s1:proposed")).toBe(true);
        expect(relatedTo("draft", "stats:user:u1")).toBe(true);
        expect(relatedTo("draft", "draft:message:m2")).toBe(false);
        expect(relatedTo("draft", "plan:search:s1")).toBe(false);
    });

    it("links reply actions to the person, the counts and the answer's draft card", () => {
        expect(relatedTo("reply", "person:candidate:c1")).toBe(true);
        expect(relatedTo("reply", "needs:user:u1")).toBe(true);
        expect(relatedTo("reply", "draft:message:m2")).toBe(true);
        expect(relatedTo("draft", "reply:message:m1")).toBe(true);
        expect(relatedTo("reply", "plan:search:s1")).toBe(false);
    });
});

describe("changedByReply", () => {
    const reply = { type: "reply", ref: "message:r1" };

    it("reads every card about the search again", () => {
        expect(changedByReply("plan:search:s1", "s1", [])).toBe(true);
        expect(changedByReply("people:search:s1:proposed", "s1", [])).toBe(true);
        expect(changedByReply("plan:search:s2", "s1", [])).toBe(false);
    });

    it("reads the cards the reply showed again, and what they change", () => {
        expect(changedByReply("reply:message:r1", "s1", [reply])).toBe(true);
        expect(changedByReply("draft:message:a1", "s1", [reply])).toBe(true);
        expect(changedByReply("person:candidate:c1", "s1", [reply])).toBe(true);
        expect(changedByReply("reply:message:r2", "s1", [reply])).toBe(false);
        expect(changedByReply("reply:message:r1", "s1", [])).toBe(false);
    });
});
