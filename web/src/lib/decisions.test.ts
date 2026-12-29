import { afterEach, describe, expect, it } from "vitest";

import type { DecisionRow } from "@/lib/api/decisions";
import { fakeApi } from "@/test/fakeApi";

import { getDecisions, toDecision } from "./decisions";

function row(id: string, text: string, search = "Senior Backend Engineer"): DecisionRow {
    return {
        id,
        kind: "person",
        status: "resolved",
        search_id: "s1",
        search_title: search,
        candidate_id: "c1",
        message_id: null,
        person_id: "p1",
        person_name: "Maya Okafor",
        payload: {},
        answer: { approve: false },
        answers: [],
        card_key: "person:candidate:c1",
        created_at: "2026-11-27T14:00:00Z",
        resolved_at: "2026-11-27T15:00:00Z",
        text,
    };
}

let restore: (() => void) | undefined;
afterEach(() => restore?.());

describe("toDecision", () => {
    it("takes the API's words, when it was answered and the search", () => {
        expect(toDecision(row("d1", "Skipped Maya Okafor"))).toEqual({
            id: "d1",
            at: "2026-11-27T15:00:00Z",
            what: "Skipped Maya Okafor",
            search: "Senior Backend Engineer",
        });
    });

    it("leaves out a row the API has no words for", () => {
        expect(toDecision(row("d2", "  "))).toBeNull();
    });
});

describe("getDecisions", () => {
    it("asks for resolved decisions, a page at a time, and passes the cursor", async () => {
        const urls: URL[] = [];
        const api = fakeApi({
            "GET /api/decisions": (_b, url) => {
                urls.push(url);
                return {
                    body: {
                        decisions: [row("d1", "Approved Priya Raman"), row("d2", "")],
                        before: "d1",
                    },
                };
            },
        });
        restore = api.restore;
        const page = await getDecisions("d9", 8);
        expect(page.before).toBe("d1");
        expect(page.decisions.map((d) => d.what)).toEqual(["Approved Priya Raman"]);
        expect(urls[0]?.searchParams.get("status")).toBe("resolved");
        expect(urls[0]?.searchParams.get("before")).toBe("d9");
        expect(urls[0]?.searchParams.get("limit")).toBe("8");
    });
});
