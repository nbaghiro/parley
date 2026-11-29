import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/http";
import type { CardOut } from "@/lib/api/conversation";

import { CardStore, changedByReply, relatedTo } from "./cards";

const plan = (status = "draft"): CardOut => ({ type: "plan", ref: "search:s1", key: "plan:search:s1", data: { status } });

describe("CardStore", () => {
  it("loads every card requested together in one call", async () => {
    const load = vi.fn((keys: readonly string[]) => Promise.resolve(keys.map((key) => ({ ...plan(), key }))));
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

  it("marks cards the API left out or couldn't find, and shows unbuilt types as their own type", async () => {
    const store = new CardStore(() =>
      Promise.resolve([
        { type: "unavailable", ref: "search:gone", key: "plan:search:gone", data: { reason: "not_found", card_type: "plan", message: "This item couldn't be found." } },
        { type: "unavailable", ref: "search:s1", key: "people:search:s1", data: { reason: "unsupported", card_type: "people", message: "Not yet." } },
      ]),
    );
    store.request("plan:search:gone");
    store.request("people:search:s1");
    store.request("file:file:missing");
    await store.flush();
    expect(store.get("plan:search:gone")).toEqual({ status: "missing", message: "This item couldn't be found." });
    expect(store.get("people:search:s1")).toMatchObject({ status: "ready", card: { type: "people" } });
    expect(store.get("file:file:missing")).toEqual({ status: "missing" });
  });

  it("shows a first load's failure, but keeps a card on screen when a refresh fails", async () => {
    let fail = true;
    const store = new CardStore(() => (fail ? Promise.reject(new ApiError(500, "x")) : Promise.resolve([plan()])));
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
    const actor = vi.fn(() => Promise.resolve(plan("live")));
    const store = new CardStore(() => Promise.resolve([plan()]), actor);
    const heard = vi.fn();
    store.subscribe(heard);
    await store.act("plan:search:s1", "start");
    expect(actor).toHaveBeenCalledWith("start", "plan:search:s1", {});
    expect(store.get("plan:search:s1")).toMatchObject({ status: "ready", card: { data: { status: "live" } } });
    expect(heard).toHaveBeenCalled();
  });

  it("refreshes only the cards picked, and a reset drops a batch already on its way", async () => {
    let release: (cards: CardOut[]) => void = () => undefined;
    const load = vi.fn(() => new Promise<CardOut[]>((resolve) => (release = resolve)));
    const store = new CardStore(load);
    store.put(plan());
    store.put({ type: "file", ref: "file:k1", key: "file:file:k1", data: {} });
    store.refresh((key) => key.startsWith("plan:"));
    const flushing = store.flush();
    expect(load).toHaveBeenCalledWith(["plan:search:s1"]);
    store.reset();
    release([plan("live")]);
    await flushing;
    expect(store.get("plan:search:s1")).toEqual({ status: "loading" });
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
