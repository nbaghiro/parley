import { afterEach, describe, expect, it } from "vitest";

import { candidateIn, closeCandidate, openCandidate, withCandidate } from "./candidate";

afterEach(() => {
    window.history.replaceState(null, "", "/");
});

describe("candidate sheet URL", () => {
    it("reads the candidate from the query", () => {
        expect(candidateIn(new URLSearchParams("candidate=c1"))).toBe("c1");
        expect(candidateIn(new URLSearchParams("candidate=%20"))).toBeNull();
        expect(candidateIn(new URLSearchParams(""))).toBeNull();
    });

    it("sets and removes the candidate, keeping other params", () => {
        expect(withCandidate("/searches/s1", "c1")).toBe("/searches/s1?candidate=c1");
        expect(withCandidate("/searches/s1?x=1&candidate=c1", "c2")).toBe(
            "/searches/s1?x=1&candidate=c2",
        );
        expect(withCandidate("/searches/s1?x=1&candidate=c1", null)).toBe("/searches/s1?x=1");
        expect(withCandidate("/?candidate=c1", null)).toBe("/");
    });

    it("opens with a new history entry and closes by replacing it", () => {
        window.history.replaceState(null, "", "/searches/s1");
        const before = window.history.length;
        openCandidate("c1");
        expect(window.location.pathname + window.location.search).toBe("/searches/s1?candidate=c1");
        expect(window.history.length).toBe(before + 1);
        closeCandidate();
        expect(window.location.pathname + window.location.search).toBe("/searches/s1");
        expect(window.history.length).toBe(before + 1);
    });
});
