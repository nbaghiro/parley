/* The draft card's logic: what the recruiter can do with it right now, the labels it shows, and
   the checks an edit has to pass before it's sent. Actions: approve, edit {subject?, body},
   discard, cancel; LinkedIn: copy_open, mark_sent. The API's `can_*` flags say what's allowed. */

import type { CardOf } from "@/lib/api/conversation";

import { EMAIL_LABELS, type EmailStatus } from "./people";

type Draft = CardOf<"draft">;
type DraftChannel = Draft["channel"];

/** LinkedIn caps a connection request note at 300 characters. */
export const LINKEDIN_NOTE_MAX = 300;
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

/** "Intro email to Priya Natarajan", "LinkedIn note to Maya Okafor". */
export function draftTitle(d: Pick<Draft, "channel" | "step" | "candidate">): string {
    const step = d.step.trim();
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

function sameDay(a: Date, b: Date): boolean {
    return (
        a.getFullYear() === b.getFullYear() &&
        a.getMonth() === b.getMonth() &&
        a.getDate() === b.getDate()
    );
}

/** "2:30 PM" today, "tomorrow at 8:30 AM", "Dec 2 at 8:30 AM" later, in the browser's time zone. */
export function whenLabel(iso: string, now: Date = new Date()): string {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    const time = date.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
    if (sameDay(date, now)) return time;
    const tomorrow = new Date(now);
    tomorrow.setDate(now.getDate() + 1);
    if (sameDay(date, tomorrow)) return `tomorrow at ${time}`;
    const opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" };
    if (date.getFullYear() !== now.getFullYear()) opts.year = "numeric";
    return `${date.toLocaleDateString("en-US", opts)} at ${time}`;
}

export const PAUSED = "It's paused, so it waits until you resume.";

/** Why an approved email is being held, by the send check that held it (api/app/checks.py). */
export const HELD_REASONS: Partial<Record<NonNullable<Draft["held"]>, string>> = {
    quiet_hours: "It's within your quiet hours.",
    daily_limit: "Today's sending limit is reached.",
    gmail: "It's waiting for Gmail.",
    schedule: "It goes on its day in the sequence.",
    paused: PAUSED,
};

/** The footer's status line. */
export function draftStatusLine(
    d: Pick<
        Draft,
        "channel" | "status" | "due_at" | "sent_at" | "from" | "problem" | "held" | "guard"
    >,
    now: Date = new Date(),
): { text: string; tone: "good" | "bad" | "neutral" | "need" } {
    if (d.status === "sent") {
        const at = d.sent_at ? whenLabel(d.sent_at, now) : "";
        if (d.channel === "linkedin")
            return { text: at ? `Marked sent ${atPhrase(at)}` : "Marked sent", tone: "good" };
        return { text: at ? `Sent ${atPhrase(at)}` : "Sent", tone: "good" };
    }
    if (d.status === "cancelled") return { text: "Discarded. Nothing was sent.", tone: "neutral" };
    if (d.status === "sending") return { text: "Sending now.", tone: "good" };
    if (d.status === "approved") {
        // Something that would stop it now (Gmail needs reconnecting, say) comes first.
        if (d.problem) return { text: `Approved. ${d.problem}`, tone: "bad" };
        // The time a pause holds it until is only when Parley looks again.
        if (d.held === "paused")
            return { text: `Approved. ${PAUSED} Cancel stops it.`, tone: "neutral" };
        const why = d.held ? HELD_REASONS[d.held] : undefined;
        if (d.due_at && new Date(d.due_at).getTime() > now.getTime()) {
            return {
                text: `Approved.${why ? ` ${why}` : ""} Sends ${atPhrase(whenLabel(d.due_at, now))}. Cancel stops it.`,
                tone: "good",
            };
        }
        if (why) return { text: `Approved. ${why} Cancel stops it.`, tone: "good" };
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

/** "at 2:30 PM" or "tomorrow at 8:30 AM", whichever reads right after a verb. */
export function atPhrase(when: string): string {
    return /^(tomorrow|[A-Z][a-z]{2} \d)/.test(when) ? when : `at ${when}`;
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
export function draftEditErrors(channel: DraftChannel, edit: DraftEdit): DraftEditErrors {
    const errors: DraftEditErrors = {};
    const subject = edit.subject.trim();
    const body = edit.body.trim();
    if (channel === "email") {
        if (!subject) errors.subject = "Add a subject line.";
        else if (subject.length > SUBJECT_MAX)
            errors.subject = `Keep the subject under ${String(SUBJECT_MAX)} characters.`;
    }
    if (!body) errors.body = "The message is empty. Write something or discard the draft.";
    else if (channel === "linkedin" && body.length > LINKEDIN_NOTE_MAX) {
        errors.body = `LinkedIn notes are limited to ${String(LINKEDIN_NOTE_MAX)} characters. This one has ${String(body.length)}.`;
    } else if (body.length > BODY_MAX)
        errors.body = "This message is too long to send. Shorten it.";
    return errors;
}

/** The args `edit` sends: only what changed, trimmed. Null when nothing changed. */
export function editArgs(
    channel: DraftChannel,
    before: DraftEdit,
    after: DraftEdit,
): Record<string, string> | null {
    const args: Record<string, string> = {};
    const body = after.body.trim();
    if (body !== before.body.trim()) args.body = body;
    if (channel === "email") {
        const subject = after.subject.trim();
        if (subject !== before.subject.trim()) args.subject = subject;
    }
    return Object.keys(args).length ? args : null;
}

/** "212 of 300", for the LinkedIn note counter. */
export function noteCounter(body: string): { text: string; over: boolean } {
    const n = body.trim().length;
    return { text: `${String(n)} of ${String(LINKEDIN_NOTE_MAX)}`, over: n > LINKEDIN_NOTE_MAX };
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
