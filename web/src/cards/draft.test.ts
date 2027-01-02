import { describe, expect, it } from "vitest";

import type { CardOf } from "@/lib/api/conversation";
import { fixtureOf } from "@/test/cards";

import {
    INMAIL_BODY_MAX,
    LINKEDIN_NOTE_MAX,
    draftCan,
    draftEditErrors,
    draftNeedsYou,
    draftStatusLine,
    draftTitle,
    draftVia,
    editArgs,
    emailNote,
    linkedinHref,
    noteCounter,
} from "./draft";

const NOW = new Date(2026, 10, 28, 10, 0); // Nov 28, 10:00 local

const INTRO = fixtureOf("Draft, intro email", "draft");

function draft(overrides: Partial<CardOf<"draft">> = {}): CardOf<"draft"> {
    return {
        ...INTRO,
        candidate: {
            ...INTRO.candidate,
            name: "Maya Okafor",
            linkedin: "https://www.linkedin.com/in/maya",
        },
        from: "sam@example.com",
        subject: "Ledger work",
        body: "Hi Maya",
        ...overrides,
    };
}

const NOTE = draft({
    channel: "linkedin",
    can_approve: false,
    can_copy_open: true,
    can_mark_sent: true,
});

describe("draftCan", () => {
    it("lets an email draft be approved, edited and discarded", () => {
        expect(draftCan(draft())).toEqual({
            approve: true,
            edit: true,
            discard: true,
            copyOpen: false,
            markSent: false,
            cancel: false,
        });
    });

    it("follows the API's flags while the draft can still change", () => {
        expect(draftCan(draft({ can_approve: false, can_edit: false }))).toMatchObject({
            approve: false,
            edit: false,
            discard: true,
        });
        expect(
            draftCan(
                draft({
                    status: "approved",
                    can_approve: false,
                    can_edit: false,
                    can_discard: false,
                    can_cancel: true,
                }),
            ),
        ).toEqual({
            approve: false,
            edit: false,
            discard: false,
            copyOpen: false,
            markSent: false,
            cancel: true,
        });
    });

    it("allows nothing once a message is sending, sent or discarded, whatever the API says", () => {
        for (const status of ["sending", "sent", "cancelled"] as const) {
            expect(draftCan(draft({ status, can_cancel: true }))).toEqual({
                approve: false,
                edit: false,
                discard: false,
                copyOpen: false,
                markSent: false,
                cancel: false,
            });
        }
    });

    it("never approves a LinkedIn note, and needs a safe profile URL to open it", () => {
        expect(draftCan(NOTE)).toEqual({
            approve: false,
            edit: true,
            discard: true,
            copyOpen: true,
            markSent: true,
            cancel: false,
        });
        expect(draftCan({ ...NOTE, can_approve: true }).approve).toBe(false);
        expect(
            draftCan({ ...NOTE, candidate: { ...NOTE.candidate, linkedin: "javascript:alert(1)" } })
                .copyOpen,
        ).toBe(false);
        expect(
            draftCan({
                ...NOTE,
                candidate: { ...NOTE.candidate, linkedin: "https://evil.example" },
            }).copyOpen,
        ).toBe(false);
    });

    it("notes how sure the address is", () => {
        expect(emailNote("verified")).toBe("verified");
        expect(emailNote("risky")).toBe("found, may bounce");
        expect(emailNote("found")).toBe("");
    });
});

describe("labels", () => {
    it("titles the card by step and channel", () => {
        expect(draftTitle(draft())).toBe("Intro email to Maya Okafor");
        expect(draftTitle(draft({ step: "" }))).toBe("Email to Maya Okafor");
        expect(draftTitle(draft({ step: "Intro email" }))).toBe("Intro email to Maya Okafor");
        expect(draftTitle(draft({ channel: "linkedin", step: "Note" }))).toBe(
            "LinkedIn note to Maya Okafor",
        );
        expect(draftTitle(draft({ channel: "linkedin", step: "" }))).toBe(
            "LinkedIn note to Maya Okafor",
        );
        expect(draftTitle(draft({ channel: "linkedin", step: "LinkedIn connect" }))).toBe(
            "LinkedIn connect to Maya Okafor",
        );
        expect(draftTitle(draft({ channel: "linkedin", inmail: true, step: "Follow-up" }))).toBe(
            "LinkedIn InMail to Maya Okafor",
        );
    });

    it("says where it goes out from", () => {
        expect(draftVia(draft())).toBe("from sam@example.com");
        expect(draftVia(draft({ from: null }))).toBe("Gmail not connected");
        expect(draftVia(draft({ channel: "linkedin" }))).toBe("you send it on LinkedIn");
    });

    it("states where the draft is", () => {
        expect(draftStatusLine(draft(), NOW)).toEqual({
            text: "Waiting for your approval",
            tone: "need",
        });
        expect(
            draftStatusLine(
                draft({ guard: "It mentions the salary range, which your guidance rules out." }),
                NOW,
            ),
        ).toEqual({
            text: "Parley held this back for you to read. It mentions the salary range, which your guidance rules out.",
            tone: "need",
        });
        expect(draftStatusLine(draft({ from: null }), NOW)).toEqual({
            text: "Connect Gmail in Settings to send this.",
            tone: "bad",
        });
        expect(
            draftStatusLine(
                draft({ problem: "Sam has sent 30 emails today, the daily limit." }),
                NOW,
            ).tone,
        ).toBe("bad");
        expect(
            draftStatusLine(
                draft({ status: "approved", due_at: new Date(2026, 10, 28, 14, 30).toISOString() }),
                NOW,
            ).text,
        ).toBe("Approved. Sends today 2:30 PM. Cancel stops it.");
        expect(
            draftStatusLine(
                draft({ status: "approved", due_at: new Date(2026, 10, 29, 8, 30).toISOString() }),
                NOW,
            ).text,
        ).toBe("Approved. Sends tomorrow 8:30 AM. Cancel stops it.");
        expect(
            draftStatusLine(
                draft({ status: "approved", due_at: new Date(2026, 10, 28, 9, 0).toISOString() }),
                NOW,
            ).text,
        ).toBe("Approved. Sending after a short grace period. Cancel stops it.");
        expect(
            draftStatusLine(
                draft({ status: "sent", sent_at: new Date(2026, 10, 28, 9, 5).toISOString() }),
                NOW,
            ),
        ).toEqual({ text: "Sent today 9:05 AM", tone: "good" });
        expect(
            draftStatusLine(
                draft({ status: "sent", sent_at: new Date(2026, 10, 24, 9, 5).toISOString() }),
                NOW,
            ).text,
        ).toBe("Sent Nov 24 9:05 AM");
        expect(
            draftStatusLine(draft({ channel: "linkedin", status: "sent", sent_at: null }), NOW)
                .text,
        ).toBe("Marked sent");
        expect(draftStatusLine(draft({ channel: "linkedin" }), NOW).text).toBe(
            "You send this one on LinkedIn.",
        );
        expect(draftStatusLine(draft({ status: "cancelled" }), NOW).text).toBe(
            "Discarded. Nothing was sent.",
        );
        expect(draftStatusLine(draft({ status: "sending" }), NOW).text).toBe("Sending now.");
        expect(draftStatusLine(draft({ status: "failed" }), NOW).tone).toBe("bad");
        expect(draftStatusLine(draft({ status: "failed" }), NOW).text).toBe(
            "This didn't send. Check it and approve it again.",
        );
        expect(
            draftStatusLine(
                draft({ status: "failed", problem: "Gmail didn't take it: Gmail answered 503." }),
                NOW,
            ),
        ).toEqual({
            text: "Gmail didn't take it: Gmail answered 503.",
            tone: "bad",
        });
    });

    it("says what an approved email is waiting on in the send check's own words", () => {
        const later = new Date(2026, 10, 28, 18, 30).toISOString();
        const quiet = "It's within your quiet hours, so this goes at 6:30 PM.";
        expect(
            draftStatusLine(
                draft({
                    status: "approved",
                    due_at: later,
                    held: "quiet_hours",
                    held_reason: quiet,
                }),
                NOW,
            ),
        ).toEqual({ text: `Approved. ${quiet} Cancel stops it.`, tone: "good" });
        // A pause names whose it is, and the time it carries is only when Parley looks again.
        expect(
            draftStatusLine(
                draft({
                    status: "approved",
                    due_at: later,
                    held: "paused",
                    held_reason: "You paused Priya.",
                }),
                NOW,
            ),
        ).toEqual({ text: "Approved. You paused Priya. Cancel stops it.", tone: "neutral" });
        // Something that would stop it now comes before why it's held.
        expect(
            draftStatusLine(
                draft({
                    status: "approved",
                    due_at: later,
                    held: "gmail",
                    held_reason: "Gmail needs reconnecting in Settings before this can send.",
                    problem: "Gmail needs reconnecting in Settings before this can send.",
                }),
                NOW,
            ),
        ).toEqual({
            text: "Approved. Gmail needs reconnecting in Settings before this can send.",
            tone: "bad",
        });
    });

    it("is amber only while it waits on the recruiter", () => {
        expect(draftNeedsYou(draft())).toBe(true);
        expect(draftNeedsYou(draft({ status: "failed" }))).toBe(true);
        expect(draftNeedsYou(draft({ status: "approved" }))).toBe(false);
        expect(draftNeedsYou(draft({ status: "sent" }))).toBe(false);
    });
});

describe("editing", () => {
    it("needs a subject and a message for an email", () => {
        expect(draftEditErrors("email", { subject: " ", body: "" })).toEqual({
            subject: "Add a subject line.",
            body: "The message is empty. Write something or discard the draft.",
        });
        expect(draftEditErrors("email", { subject: "x".repeat(201), body: "Hi" }).subject).toBe(
            "Keep the subject under 200 characters.",
        );
        expect(draftEditErrors("email", { subject: "Hi", body: "Hello" })).toEqual({});
    });

    it("holds a LinkedIn note to LinkedIn's limit and ignores the subject", () => {
        expect(draftEditErrors("linkedin", { subject: "", body: "Hi Maya" })).toEqual({});
        expect(
            draftEditErrors("linkedin", { subject: "", body: "x".repeat(LINKEDIN_NOTE_MAX + 1) })
                .body,
        ).toBe("LinkedIn notes are limited to 300 characters. This one has 301.");
    });

    it("holds an InMail to LinkedIn's subject and message limits", () => {
        expect(
            draftEditErrors("inmail", { subject: "Ledger work", body: "x".repeat(1_900) }),
        ).toEqual({});
        expect(draftEditErrors("inmail", { subject: " ", body: "x".repeat(1_901) })).toEqual({
            subject: "Add a subject line for the InMail.",
            body: "InMails are limited to 1,900 characters. This one has 1,901.",
        });
        expect(draftEditErrors("inmail", { subject: "x".repeat(201), body: "Hi" }).subject).toBe(
            "InMail subjects are limited to 200 characters. This one has 201.",
        );
    });

    it("sends only what changed, trimmed", () => {
        const before = { subject: "Ledger work", body: "Hi Maya" };
        expect(editArgs("email", before, { subject: "Ledger work ", body: "Hi Maya" })).toBeNull();
        expect(
            editArgs("email", before, { subject: "Ledger work", body: " Hi Maya, quick one " }),
        ).toEqual({ body: "Hi Maya, quick one" });
        expect(editArgs("email", before, { subject: "New", body: "New body" })).toEqual({
            subject: "New",
            body: "New body",
        });
        expect(editArgs("linkedin", before, { subject: "Ignored", body: "Hi Maya" })).toBeNull();
        expect(editArgs("inmail", before, { subject: "New", body: "Hi Maya" })).toEqual({
            subject: "New",
        });
    });

    it("counts a LinkedIn note against the limit", () => {
        expect(noteCounter("  Hi Maya  ")).toEqual({ text: "7 of 300", over: false });
        expect(noteCounter("x".repeat(301)).over).toBe(true);
        expect(noteCounter("x".repeat(1_901), INMAIL_BODY_MAX)).toEqual({
            text: "1,901 of 1,900",
            over: true,
        });
    });
});

describe("linkedinHref", () => {
    it("opens only https LinkedIn profiles", () => {
        expect(linkedinHref("https://www.linkedin.com/in/maya")).toBe(
            "https://www.linkedin.com/in/maya",
        );
        expect(linkedinHref("linkedin.com/in/maya")).toBe("https://linkedin.com/in/maya");
        expect(linkedinHref("http://ca.linkedin.com/in/maya")).toBe(
            "https://ca.linkedin.com/in/maya",
        );
        expect(linkedinHref("javascript:alert(1)")).toBeNull();
        expect(linkedinHref("https://linkedin.com.evil.example/in/maya")).toBeNull();
        expect(linkedinHref("https://evil.example/linkedin.com")).toBeNull();
        expect(linkedinHref("")).toBeNull();
        expect(linkedinHref(null)).toBeNull();
    });
});
