import { describe, expect, it } from "vitest";

import { fixtureOf } from "@/test/cards";
import { must } from "@/test/helpers";

import {
    answerEditArgs,
    answerEditErrors,
    answerOf,
    intentTone,
    replyCan,
    replyNeedsYou,
    replyStatusLine,
    replyTitle,
    replyVia,
} from "./reply";

const NOW = new Date(2026, 10, 28, 10, 0);

const OPEN = {
    ...fixtureOf("Reply, with an answer drafted", "reply"),
    received_at: new Date(2026, 10, 28, 9, 38).toISOString(),
};

describe("answerOf", () => {
    it("treats an empty draft answer as no answer", () => {
        expect(answerOf(OPEN)?.message_id).toBe("fixture-answer");
        expect(answerOf({ answer: { ...must(OPEN.answer), body: "" } })).toBeNull();
        expect(
            answerOf({ answer: { ...must(OPEN.answer), body: "", status: "sent" } }),
        ).not.toBeNull();
    });
});

describe("replyCan", () => {
    it("allows what the API's flags allow while the reply is open", () => {
        expect(replyCan(OPEN)).toEqual({ send: true, edit: true, takeOver: true, notNow: true });
        expect(replyCan({ ...OPEN, can_send_answer: false, can_not_now: false })).toEqual({
            send: false,
            edit: true,
            takeOver: true,
            notNow: false,
        });
    });

    it("allows nothing while Parley reads it or once handled, whatever the API says", () => {
        for (const state of ["reading", "answered", "taken_over", "not_now", "closed"] as const) {
            expect(replyCan({ ...OPEN, state })).toEqual({
                send: false,
                edit: false,
                takeOver: false,
                notNow: false,
            });
        }
    });
});

describe("labels", () => {
    const r = OPEN;

    it("titles and places the reply", () => {
        expect(replyTitle(r)).toBe("Fatima Haddad replied");
        expect(replyVia(r, NOW)).toBe("by email · today 9:38 AM");
        expect(replyVia({ ...r, channel: "linkedin", received_at: null }, NOW)).toBe("on LinkedIn");
    });

    it("is amber only while open", () => {
        expect(replyNeedsYou(r)).toBe(true);
        expect(replyNeedsYou({ ...r, state: "answered" })).toBe(false);
        expect(replyNeedsYou({ ...r, state: "reading" })).toBe(false);
    });

    it("colours the intent", () => {
        expect(intentTone("interested")).toBe("good");
        expect(intentTone("opt_out")).toBe("bad");
        expect(intentTone("question")).toBe("neutral");
    });

    it("says what's happening in the footer", () => {
        expect(replyStatusLine(r, NOW)).toEqual({
            text: "Parley stopped the follow-ups to Fatima. The answer waits for you.",
            tone: "need",
        });
        expect(
            replyStatusLine({ ...r, state: "reading", intent: null, answer: null }, NOW),
        ).toEqual({ text: "Parley is reading Fatima's reply.", tone: "neutral" });
        expect(replyStatusLine({ ...r, answer: null }, NOW).text).toBe(
            "Parley didn't draft an answer. Write one here, or take over and reply to Fatima yourself.",
        );
        expect(replyStatusLine({ ...r, state: "taken_over" }, NOW).text).toBe(
            "You took over. Parley stopped follow-ups to Fatima and won't answer for you.",
        );
        expect(replyStatusLine({ ...r, state: "not_now" }, NOW).text).toBe(
            "Marked not now. Parley won't follow up with Fatima.",
        );
        const due = new Date(2026, 10, 28, 10, 30).toISOString();
        expect(
            replyStatusLine(
                {
                    ...r,
                    state: "answered",
                    answer: { ...must(r.answer), status: "approved", due_at: due },
                },
                NOW,
            ).text,
        ).toBe("Approved. Sends today 10:30 AM.");
        const sent = new Date(2026, 10, 28, 9, 50).toISOString();
        expect(
            replyStatusLine(
                {
                    ...r,
                    state: "answered",
                    answer: { ...must(r.answer), status: "sent", sent_at: sent },
                },
                NOW,
            ),
        ).toEqual({ text: "Answer sent today 9:50 AM", tone: "good" });
        expect(replyStatusLine({ ...r, problem: "Gmail needs reconnecting." }, NOW).tone).toBe(
            "bad",
        );
        // On LinkedIn the recruiter sends the answer and marks it sent.
        expect(replyStatusLine({ ...r, channel: "linkedin" }, NOW)).toEqual({
            text: "Copy the answer, send it to Fatima on LinkedIn, then mark it sent.",
            tone: "need",
        });
        expect(
            replyStatusLine(
                {
                    ...r,
                    channel: "linkedin",
                    state: "answered",
                    answer: { ...must(r.answer), status: "sent", sent_at: sent },
                },
                NOW,
            ).text,
        ).toBe("Answer marked sent on LinkedIn today 9:50 AM");
        const held = {
            ...must(r.answer),
            status: "approved" as const,
            due_at: due,
            held: "quiet_hours" as const,
            held_reason: "It's within your quiet hours, so this goes at 10:30 AM.",
        };
        expect(replyStatusLine({ ...r, state: "answered", answer: held }, NOW).text).toBe(
            "Approved. It's within your quiet hours, so this goes at 10:30 AM.",
        );
        const paused = { ...held, held: "paused" as const, held_reason: "This search is paused." };
        expect(replyStatusLine({ ...r, state: "answered", answer: paused }, NOW)).toEqual({
            text: "Approved. This search is paused.",
            tone: "neutral",
        });
    });
});

describe("editing the answer", () => {
    it("needs a body and a subject that isn't too long", () => {
        expect(answerEditErrors({ subject: "", body: "  " }).body).toMatch(/empty/);
        expect(answerEditErrors({ subject: "x".repeat(201), body: "ok" }).subject).toMatch(
            /under 200/,
        );
        expect(answerEditErrors({ subject: "", body: "ok" })).toEqual({});
    });

    it("sends only what changed", () => {
        const before = { subject: "Re: Hi", body: "Hello" };
        expect(answerEditArgs("email", before, { subject: "Re: Hi", body: "Hello " })).toBeNull();
        expect(answerEditArgs("email", before, { subject: "Re: Hi", body: " Hi there " })).toEqual({
            body: "Hi there",
        });
        expect(answerEditArgs("email", before, { subject: "Re: Hello", body: "Hello" })).toEqual({
            subject: "Re: Hello",
        });
        expect(answerEditArgs("linkedin", before, { subject: "Other", body: "Hello" })).toBeNull();
    });
});
