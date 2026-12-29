import { describe, expect, it } from "vitest";

import { canRemove, entryProblem, normaliseEntry, toEntry } from "./neverContact";

describe("toEntry", () => {
    it("shows the address, then the profile, then the name", () => {
        const base = {
            person_id: "p1",
            name: "Maya Okafor",
            reason: "opted_out" as const,
            since: "2026-11-01T00:00:00Z",
        };
        expect(
            toEntry({
                ...base,
                email: "maya@example.com",
                emails: ["maya@example.com"],
                linkedin: null,
            }).value,
        ).toBe("maya@example.com");
        expect(
            toEntry({
                ...base,
                email: null,
                emails: [],
                linkedin: "https://www.linkedin.com/in/maya",
            }).value,
        ).toBe("https://www.linkedin.com/in/maya");
        expect(toEntry({ ...base, email: null, emails: [], linkedin: null })).toMatchObject({
            id: "p1",
            value: "Maya Okafor",
            reason: "opted_out",
        });
    });
});

describe("normaliseEntry and entryProblem", () => {
    it("takes an email or a LinkedIn profile URL", () => {
        expect(normaliseEntry("  Maya@Example.COM ")).toBe("maya@example.com");
        expect(normaliseEntry("linkedin.com/in/maya-okafor/")).toBe(
            "https://www.linkedin.com/in/maya-okafor",
        );
        expect(normaliseEntry("https://ca.linkedin.com/in/maya?trk=x")).toBe(
            "https://www.linkedin.com/in/maya",
        );
        expect(normaliseEntry("https://linkedin.com/company/northwind")).toBeNull();
        expect(normaliseEntry("not an address")).toBeNull();
    });

    it("says what to fix before sending", () => {
        expect(entryProblem("")).toBe("Enter an email address or a LinkedIn profile URL.");
        expect(entryProblem("maya")).toMatch(/^That isn't an email address/);
        expect(entryProblem("MAYA@example.com", [{ value: "maya@example.com" }])).toBe(
            "That's already on the list.",
        );
        expect(entryProblem("maya@example.com")).toBeNull();
    });

    it("keeps unsubscribes, bounces and complaints on the list", () => {
        expect(canRemove({ reason: "by_you" })).toBe(true);
        expect(canRemove({ reason: "opted_out" })).toBe(false);
        expect(canRemove({ reason: "bounced" })).toBe(false);
        expect(canRemove({ reason: "complained" })).toBe(false);
    });
});
