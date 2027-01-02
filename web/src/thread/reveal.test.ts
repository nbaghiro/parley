import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { must } from "@/test/helpers";

import { pacer, revealStep } from "./reveal";
import type { StreamingReply } from "./useConversation";

const reply = (text: string, cards: StreamingReply["cards"] = []): StreamingReply => ({
    id: "m1",
    speaker: "parley",
    text,
    cards,
    status: null,
    error: null,
});

describe("revealStep", () => {
    it("moves forward, ends on a word, and never passes what arrived", () => {
        const text = "Here is the plan for the search, with five lines to score against.";
        const next = revealStep(0, text, 24);
        expect(next).toBeGreaterThan(0);
        expect(next).toBeLessThan(text.length);
        expect([" ", undefined]).toContain(text[next]);
        expect(revealStep(text.length - 2, text, 1000)).toBe(text.length);
        expect(revealStep(10, "short", 24)).toBe(5);
    });

    it("drains a large backlog in well under two seconds", () => {
        const text = "word ".repeat(400);
        let shown = 0;
        let ms = 0;
        while (shown < text.length && ms < 5000) {
            shown = revealStep(shown, text, 24);
            ms += 24;
        }
        expect(ms).toBeLessThan(2000);
    });
});

describe("pacer", () => {
    beforeEach(() => {
        vi.useFakeTimers();
    });
    afterEach(() => {
        vi.useRealTimers();
    });

    it("shows a block of text over several steps, and a card once the text before it is out", async () => {
        const seen: StreamingReply[] = [];
        const p = pacer((r) => seen.push(r));
        const text =
            "Parley read the description and drafted a plan with five scoring lines for you.";
        p.update(reply(text));
        p.update(reply(text, [{ type: "plan", ref: "search:s1" }]));
        p.update(
            reply(`${text} Start it when it looks right.`, [{ type: "plan", ref: "search:s1" }]),
        );
        let drained = false;
        void p.drained().then(() => {
            drained = true;
        });
        await vi.advanceTimersByTimeAsync(48);
        const early = must(seen[seen.length - 1]);
        expect(early.text.length).toBeGreaterThan(0);
        expect(early.text.length).toBeLessThan(text.length);
        expect(early.cards).toEqual([]);
        expect(drained).toBe(false);
        await vi.advanceTimersByTimeAsync(3000);
        const last = must(seen[seen.length - 1]);
        expect(last.text).toBe(`${text} Start it when it looks right.`);
        expect(last.cards).toEqual([{ type: "plan", ref: "search:s1" }]);
        const firstWithCard = must(seen.find((r) => r.cards.length > 0));
        expect(firstWithCard.text.length).toBeGreaterThanOrEqual(text.length);
        expect(drained).toBe(true);
    });

    it("shows everything at once when instant, and a status change without waiting", async () => {
        const seen: StreamingReply[] = [];
        const p = pacer((r) => seen.push(r), { instant: true });
        p.update(reply("All of it.", [{ type: "plan", ref: "search:s1" }]));
        expect(seen[0]).toMatchObject({
            text: "All of it.",
            cards: [{ type: "plan", ref: "search:s1" }],
        });
        p.update({ ...reply("All of it."), status: "Scoring 20 people" });
        expect(must(seen[1]).status).toBe("Scoring 20 people");
        await expect(p.drained()).resolves.toBeUndefined();
    });

    it("stop releases anyone waiting", async () => {
        const p = pacer(() => undefined);
        p.update(reply("A long answer that is still being revealed when the recruiter leaves."));
        const waiting = p.drained();
        p.stop();
        await expect(waiting).resolves.toBeUndefined();
    });
});
