import { describe, expect, it } from "vitest";

import { toDecision, type DecisionRow } from "./decisions";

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
