/* The draft card's logic: what the recruiter can do with it right now, the labels it shows, and
   the checks an edit has to pass before it's sent. Actions: approve, edit {subject?, body},
   discard, cancel; LinkedIn (a connection note or an InMail): copy_open, mark_sent. The API's
   `can_*` flags say what's allowed. */

import type { CardOf } from "@/lib/api/conversation";
import { whenLabel } from "@/thread/days";

import { EMAIL_LABELS, type EmailStatus } from "./people";

type Draft = CardOf<"draft">;
/** What an edit is checked against: an email, a LinkedIn connection note or an InMail. */
export type DraftKind = Draft["channel"] | "inmail";

/** LinkedIn caps a connection request note at 200 characters, and an InMail's subject at 200
    and its message at 1,900. */
export const LINKEDIN_NOTE_MAX = 200;
export const INMAIL_SUBJECT_MAX = 200;
export const INMAIL_BODY_MAX = 1_900;
export const SUBJECT_MAX = 200;
export const BODY_MAX = 10_000;

interface DraftCan {
    approve: boolean;
    edit: boolean;
    discard: boolean;
    copyOpen: boolean;
    markSent: boolean;
    cancel: boolean;
}

const NOTHING: DraftCan = {
    approve: false,
    edit: false,
    discard: false,
    copyOpen: false,
    markSent: false,
    cancel: false,
};

/** What the API allows, held to what the channel can do: email drafts are approved and then sent
    after a short grace period; LinkedIn notes are copied, sent by the recruiter on LinkedIn,
    then marked sent. Nothing changes once a message has gone or is going, and a profile only
    opens when its URL is a safe LinkedIn one. */
export function draftCan(
    d: Pick<
        Draft,
        | "channel"
        | "status"
        | "candidate"
        | "can_approve"
        | "can_edit"
        | "can_discard"
        | "can_copy_open"
        | "can_mark_sent"
        | "can_cancel"
    >,
): DraftCan {
    if (d.status === "sent" || d.status === "cancelled" || d.status === "sending") return NOTHING;
    return {
        approve: d.can_approve && d.channel === "email",
        edit: d.can_edit,
        discard: d.can_discard,
        copyOpen:
            d.can_copy_open &&
            d.channel === "linkedin" &&
            linkedinHref(d.candidate.linkedin) !== null,
        markSent: d.can_mark_sent && d.channel === "linkedin",
        cancel: d.can_cancel,
    };
}

/** "verified" beside the address an email goes to. */
export function emailNote(status: EmailStatus): string {
    if (status === "verified") return "verified";
    if (status === "risky") return EMAIL_LABELS.risky.toLowerCase();
    if (status === "invalid") return EMAIL_LABELS.invalid.toLowerCase();
    return "";
}

/** Amber only while the draft waits on the recruiter. */
export function draftNeedsYou(d: Pick<Draft, "status">): boolean {
    return d.status === "draft" || d.status === "failed";
}

export function draftKind(d: Pick<Draft, "channel" | "inmail">): DraftKind {
    return d.channel === "linkedin" && d.inmail ? "inmail" : d.channel;
}

/** "Intro email to Priya Natarajan", "LinkedIn note to Maya Okafor", "LinkedIn InMail to Sam
    Lee". */
export function draftTitle(d: Pick<Draft, "channel" | "inmail" | "step" | "candidate">): string {
    const step = d.step.trim();
    if (d.channel === "linkedin" && d.inmail) return `LinkedIn InMail to ${d.candidate.name}`;
    if (d.channel === "linkedin") {
        const label =
            step && !/linkedin/i.test(step)
                ? `LinkedIn ${step.toLowerCase()}`
                : step || "LinkedIn note";
        return `${label} to ${d.candidate.name}`;
    }
    const label = step ? (/email/i.test(step) ? step : `${step} email`) : "Email";
    return `${label} to ${d.candidate.name}`;
}

/** The line beside the title: where it goes out from. */
export function draftVia(d: Pick<Draft, "channel" | "from">): string {
    if (d.channel === "linkedin") return "you send it on LinkedIn";
    return d.from ? `from ${d.from}` : "Gmail not connected";
}

/** The footer's status line. */
export function draftStatusLine(
    d: Pick<
        Draft,
        | "channel"
        | "status"
        | "due_at"
        | "sent_at"
        | "from"
        | "problem"
        | "held"
        | "held_reason"
        | "guard"
    >,
    now: Date = new Date(),
): { text: string; tone: "good" | "bad" | "neutral" | "need" } {
    if (d.status === "sent") {
        const at = d.sent_at ? whenLabel(d.sent_at, now) : "";
        if (d.channel === "linkedin")
            return { text: at ? `Marked sent ${at}` : "Marked sent", tone: "good" };
        return { text: at ? `Sent ${at}` : "Sent", tone: "good" };
    }
    if (d.status === "cancelled") return { text: "Discarded. Nothing was sent.", tone: "neutral" };
    if (d.status === "sending") return { text: "Sending now.", tone: "good" };
    if (d.status === "approved") {
        // Something that would stop it now (Gmail needs reconnecting, say) comes first.
        if (d.problem) return { text: `Approved. ${d.problem}`, tone: "bad" };
        // The send check that holds it says why and when, in the API's words.
        if (d.held_reason)
            return {
                text: `Approved. ${d.held_reason} Cancel stops it.`,
                tone: d.held === "paused" ? "neutral" : "good",
            };
        if (d.due_at && new Date(d.due_at).getTime() > now.getTime()) {
            return {
                text: `Approved. Sends ${whenLabel(d.due_at, now)}. Cancel stops it.`,
                tone: "good",
            };
        }
        return {
            text: "Approved. Sending after a short grace period. Cancel stops it.",
            tone: "good",
        };
    }
    if (d.status === "failed")
        return {
            text: d.problem || "This didn't send. Check it and approve it again.",
            tone: "bad",
        };
    if (d.problem) return { text: d.problem, tone: "bad" };
    if (d.guard) return { text: `Parley held this back for you to read. ${d.guard}`, tone: "need" };
    if (d.channel === "email" && !d.from)
        return { text: "Connect Gmail in Settings to send this.", tone: "bad" };
    if (d.channel === "linkedin") return { text: "You send this one on LinkedIn.", tone: "need" };
    return { text: "Waiting for your approval", tone: "need" };
}

interface DraftEdit {
    subject: string;
    body: string;
}

export interface DraftEditErrors {
    subject?: string;
    body?: string;
}

/** What's wrong with an edit, field by field; empty when it can be saved. */
export function draftEditErrors(kind: DraftKind, edit: DraftEdit): DraftEditErrors {
    const errors: DraftEditErrors = {};
    const subject = edit.subject.trim();
    const body = edit.body.trim();
    if (kind === "email") {
        if (!subject) errors.subject = "Add a subject line.";
        else if (subject.length > SUBJECT_MAX)
            errors.subject = `Keep the subject under ${String(SUBJECT_MAX)} characters.`;
    } else if (kind === "inmail") {
        if (!subject) errors.subject = "Add a subject line for the InMail.";
        else if (subject.length > INMAIL_SUBJECT_MAX)
            errors.subject = `InMail subjects are limited to ${String(INMAIL_SUBJECT_MAX)} characters. This one has ${String(subject.length)}.`;
    }
    if (!body) errors.body = "The message is empty. Write something or discard the draft.";
    else if (kind === "linkedin" && body.length > LINKEDIN_NOTE_MAX) {
        errors.body = `LinkedIn notes are limited to ${String(LINKEDIN_NOTE_MAX)} characters. This one has ${String(body.length)}.`;
    } else if (kind === "inmail" && body.length > INMAIL_BODY_MAX) {
        errors.body = `InMails are limited to ${INMAIL_BODY_MAX.toLocaleString("en-US")} characters. This one has ${body.length.toLocaleString("en-US")}.`;
    } else if (body.length > BODY_MAX)
        errors.body = "This message is too long to send. Shorten it.";
    return errors;
}

/** The args `edit` sends: only what changed, trimmed. Null when nothing changed. */
export function editArgs(
    kind: DraftKind,
    before: DraftEdit,
    after: DraftEdit,
): Record<string, string> | null {
    const args: Record<string, string> = {};
    const body = after.body.trim();
    if (body !== before.body.trim()) args.body = body;
    if (kind !== "linkedin") {
        const subject = after.subject.trim();
        if (subject !== before.subject.trim()) args.subject = subject;
    }
    return Object.keys(args).length ? args : null;
}

/** "112 of 200", for the LinkedIn note counter; "212 of 1,900" for an InMail's. */
export function noteCounter(
    body: string,
    max: number = LINKEDIN_NOTE_MAX,
): { text: string; over: boolean } {
    const n = body.trim().length;
    return {
        text: `${n.toLocaleString("en-US")} of ${max.toLocaleString("en-US")}`,
        over: n > max,
    };
}

/** A LinkedIn profile URL that's safe to open: https on linkedin.com only. A bare
    `linkedin.com/in/...` gets https added; anything else is null. */
export function linkedinHref(value: string | null | undefined): string | null {
    const raw = (value ?? "").trim();
    if (!raw) return null;
    const withScheme = /^[a-z]+:\/\//i.test(raw) ? raw : `https://${raw.replace(/^\/+/, "")}`;
    let url: URL;
    try {
        url = new URL(withScheme);
    } catch {
        return null;
    }
    if (url.protocol !== "https:" && url.protocol !== "http:") return null;
    const host = url.hostname.toLowerCase();
    if (host !== "linkedin.com" && !host.endsWith(".linkedin.com")) return null;
    url.protocol = "https:";
    return url.toString();
}
