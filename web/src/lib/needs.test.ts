import { describe, expect, it } from "vitest";

import type { Schema } from "@/lib/api/client";
import { fixtureOf, fixturePlan } from "@/test/cards";
import { must } from "@/test/helpers";

import {
    batchable,
    inTab,
    mergeReview,
    nextWaiting,
    parseTab,
    progressLabel,
    step,
    toNeeds,
    visibleTabs,
    type NeedItem,
} from "./needs";

/** A needs item whose card didn't come along, so it stands in as unavailable. */
const raw = (
    type: string,
    ref: string,
    extra: Partial<Schema<"NeedItem">> = {},
): Schema<"NeedItem"> => ({
    key: `${type}:${ref}`,
    type,
    ref,
    decision_id: null,
    search_id: null,
    search_title: "",
    data: {
        type: "unavailable",
        key: `${type}:${ref}`,
        ref,
        card_type: type,
        reason: "not_found",
        message: "",
    },
    ...extra,
});

describe("toNeeds", () => {
    it("reads the groups and keeps hand-offs first", () => {
        const needs = toNeeds({
            total: 6,
            groups: [
                {
                    key: "people",
                    label: "People to review",
                    count: 3,
                    items: [
                        raw("person", "candidate:c1", {
                            decision_id: "d1",
                            search_id: "s1",
                            search_title: "Payments",
                        }),
                    ],
                },
                { key: "drafts", label: "Messages", count: 1, items: [raw("draft", "message:m1")] },
                { key: "replies", label: "Replies", count: 1, items: [raw("reply", "message:m2")] },
                {
                    key: "handoffs",
                    label: "Handed to you",
                    count: 1,
                    items: [raw("person", "candidate:c3")],
                },
                {
                    key: "connections",
                    label: "Connections",
                    count: 1,
                    items: [raw("connection", "connection:gmail")],
                },
                { key: "proposals", label: "Suggestions", count: 0, items: [] },
            ],
        });
        expect(needs.items.map((i) => i.key)).toEqual([
            "person:candidate:c3",
            "reply:message:m2",
            "draft:message:m1",
            "person:candidate:c1",
            "connection:connection:gmail",
        ]);
        expect(needs.items[3]).toMatchObject({
            kind: "people",
            decisionId: "d1",
            searchId: "s1",
            searchTitle: "Payments",
        });
        expect(needs.counts).toEqual({
            handoffs: 1,
            replies: 1,
            drafts: 1,
            people: 3,
            proposals: 0,
            connections: 1,
        });
        expect(needs.total).toBe(6);
    });

    it("keeps the card data when it came along, and drops repeats", () => {
        const needs = toNeeds({
            total: 1,
            groups: [
                {
                    key: "drafts",
                    label: "Messages",
                    count: 1,
                    items: [
                        raw("draft", "message:m1", {
                            data: {
                                ...fixtureOf("Draft, intro email", "draft"),
                                key: "draft:message:m1",
                                subject: "Hi",
                            },
                        }),
                        raw("draft", "message:m1"),
                    ],
                },
            ],
        });
        expect(needs.items).toHaveLength(1);
        expect(must(needs.items[0]).card).toMatchObject({ key: "draft:message:m1", subject: "Hi" });
    });

    it("finds the people that can be approved together", () => {
        const list = [
            item("person:candidate:a", "people", "d1"),
            item("person:candidate:b", "people", "d2"),
            item("person:candidate:c", "handoffs", "d3"),
        ];
        expect(batchable(list, new Set(["person:candidate:b"])).map((i) => i.key)).toEqual([
            "person:candidate:a",
        ]);
    });
});

function item(
    key: string,
    kind: NeedItem["kind"] = "drafts",
    decisionId: string | null = null,
): NeedItem {
    const [type, ...rest] = key.split(":");
    return {
        key,
        type: must(type),
        ref: rest.join(":"),
        kind,
        decisionId,
        searchId: null,
        searchTitle: "",
        card: { ...fixturePlan("s1"), key },
    };
}

describe("the review list", () => {
    it("keeps items in place, adds new ones at the end and reports what cleared", () => {
        const { items, cleared } = mergeReview(
            [item("draft:message:a"), item("draft:message:b")],
            [item("draft:message:b"), item("reply:message:c", "replies")],
        );
        expect(items.map((i) => i.key)).toEqual([
            "draft:message:a",
            "draft:message:b",
            "reply:message:c",
        ]);
        expect([...cleared]).toEqual(["draft:message:a"]);
    });

    it("filters by tab and shows tabs for the kinds present", () => {
        const list = [item("draft:message:a"), item("reply:message:b", "replies")];
        expect(list.filter((i) => inTab(i, "replies")).map((i) => i.key)).toEqual([
            "reply:message:b",
        ]);
        expect(list.filter((i) => inTab(i, "all"))).toHaveLength(2);
        expect(visibleTabs(list)).toEqual(["all", "replies", "drafts"]);
        expect(parseTab("proposals")).toBe("proposals");
        expect(parseTab("checks")).toBe("all");
    });

    it("moves with J and K inside the list", () => {
        expect(step(-1, 3, 1)).toBe(0);
        expect(step(-1, 3, -1)).toBe(2);
        expect(step(0, 3, -1)).toBe(0);
        expect(step(2, 3, 1)).toBe(2);
        expect(step(1, 3, 1)).toBe(2);
        expect(step(0, 0, 1)).toBe(-1);
    });

    it("finds the next item still waiting, wrapping round", () => {
        const keys = ["a", "b", "c", "d"];
        expect(nextWaiting(keys, new Set(["a", "b"]), 1)).toBe(2);
        expect(nextWaiting(keys, new Set(["c", "d"]), 2)).toBe(0);
        expect(nextWaiting(keys, new Set(keys), 0)).toBe(-1);
    });

    it("labels progress", () => {
        expect(progressLabel(3, 7)).toBe("3 of 7 cleared");
    });
});
