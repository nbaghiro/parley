import { describe, expect, it } from "vitest";

import type { Search } from "@/lib/api/conversation";
import { PLAN_BRIEF, fixtureRules } from "@/test/cards";

import { searchChips } from "./searchChips";

const NOW = new Date("2026-11-28T12:00:00Z");
const BRIEF: Search["brief"] = {
    ...PLAN_BRIEF,
    line: { ...PLAN_BRIEF.line, value: 70 },
    guidance: { ...PLAN_BRIEF.guidance, value: [] },
};
const NOBODY = {
    found: 0,
    approved: 0,
    contacted: 0,
    replied: 0,
    interested: 0,
    handed_off: 0,
    skipped: 0,
    declined: 0,
    bounced: 0,
    in_outreach: 0,
};

function search(over: Partial<Search> = {}): Search {
    return {
        id: "s1",
        title: "Registered Nurse, ICU",
        status: "draft",
        closed_reason: null,
        brief: BRIEF,
        rules: {
            autonomy: null,
            target: null,
            sequence: null,
            answers: null,
            handoff: null,
            credits: null,
        },
        effective: fixtureRules(),
        pipeline: NOBODY,
        next_step: null,
        status_line: "",
        needs: 0,
        started_at: null,
        closed_at: null,
        created_at: "2026-11-28T11:00:00Z",
        ...over,
    };
}

describe("searchChips", () => {
    it("offers a draft a higher fit line and no change of location", () => {
        expect(searchChips(search(), NOW)).toEqual([
            "Raise the fit line to 75",
            "Never mention the salary range",
        ]);
    });

    it("leaves out what the plan's guidance already holds", () => {
        expect(
            searchChips(search({ brief: { ...BRIEF, guidance: PLAN_BRIEF.guidance } }), NOW),
        ).toEqual(["Raise the fit line to 75"]);
    });

    it("offers a search that just started only a lower fit line", () => {
        const started = search({ status: "running", started_at: "2026-11-28T11:59:00Z" });
        expect(searchChips(started, NOW)).toEqual(["Lower the fit line to 65"]);
    });

    it("asks about the night once the search has run for a day", () => {
        const older = search({ status: "running", started_at: "2026-11-27T11:00:00Z" });
        expect(searchChips(older, NOW)).toEqual([
            "What happened overnight?",
            "Lower the fit line to 65",
        ]);
    });

    it("offers more like the approved ones once someone was approved, wherever they are now", () => {
        const contacted = search({
            status: "running",
            started_at: "2026-11-28T11:00:00Z",
            pipeline: { ...NOBODY, found: 9, contacted: 1, in_outreach: 1 },
        });
        expect(searchChips(contacted, NOW)).toEqual([
            "Find more people like the ones I approved",
            "Lower the fit line to 65",
        ]);
        const skippedOnly = search({
            status: "running",
            started_at: "2026-11-28T11:00:00Z",
            pipeline: { ...NOBODY, found: 9, skipped: 9 },
        });
        expect(searchChips(skippedOnly, NOW)).toEqual(["Lower the fit line to 65"]);
    });

    it("doesn't count someone declined by a never-contact entry as approved", () => {
        const neverContacted = search({
            status: "running",
            started_at: "2026-11-28T11:00:00Z",
            pipeline: { ...NOBODY, found: 9, declined: 1 },
        });
        expect(searchChips(neverContacted, NOW)).toEqual(["Lower the fit line to 65"]);
    });

    it("offers a fit line only inside 0 to 100", () => {
        const top = search({ brief: { ...BRIEF, line: { ...BRIEF.line, value: 98 } } });
        expect(searchChips(top, NOW)).toEqual(["Never mention the salary range"]);
    });

    it("asks a paused search what's waiting and offers a closed one nothing", () => {
        expect(searchChips(search({ status: "paused" }), NOW)).toEqual([
            "What's waiting while this is paused?",
        ]);
        expect(searchChips(search({ status: "closed" }), NOW)).toEqual([]);
    });
});
