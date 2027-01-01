/* The reply card's logic: what the recruiter can do with it now, and the labels it shows.
   Actions: send_answer, edit_answer {subject?, body}, take_over, not_now. The API's `can_*`
   flags say what's allowed while the reply is open.

   The answer draft is a message with status draft; send_answer approves it and the worker sends
   it after the send checks, like any approved draft. */

import type { CardOf } from "@/lib/api/conversation";
import { firstName } from "@/lib/format";

import { BODY_MAX, HELD_REASONS, PAUSED, SUBJECT_MAX, atPhrase, whenLabel } from "./draft";

type Reply = CardOf<"reply">;
type Intent = NonNullable<Reply["intent"]>;

interface ReplyCan {
    send: boolean;
    edit: boolean;
    takeOver: boolean;
    notNow: boolean;
}

/** The answer on the card, unless it's an empty draft (nothing written yet). */
export function answerOf(r: Pick<Reply, "answer">): Reply["answer"] {
    const answer = r.answer;
    return answer && (answer.body || answer.status !== "draft") ? answer : null;
}

/** What the API allows while the reply is open. While Parley is still reading it, and once
    it's answered, taken over or closed, nothing happens on the card. */
export function replyCan(
    r: Pick<
        Reply,
        "state" | "can_send_answer" | "can_edit_answer" | "can_take_over" | "can_not_now"
    >,
): ReplyCan {
    if (r.state !== "open") return { send: false, edit: false, takeOver: false, notNow: false };
    return {
        send: r.can_send_answer,
        edit: r.can_edit_answer,
        takeOver: r.can_take_over,
        notNow: r.can_not_now,
    };
}

/** Amber only while the reply waits on the recruiter. */
export function replyNeedsYou(r: Pick<Reply, "state">): boolean {
    return r.state === "open";
}

export const INTENT_LABELS: Record<Intent, string> = {
    interested: "Interested",
    question: "Question",
    not_now: "Not now",
    decline: "Not interested",
    opt_out: "Opted out",
};

export function intentTone(intent: Intent | null): "good" | "neutral" | "bad" {
    if (intent === "interested") return "good";
    if (intent === "opt_out" || intent === "decline") return "bad";
    return "neutral";
}

/** "Hannah Lee replied". */
export function replyTitle(r: Pick<Reply, "candidate">): string {
    return `${r.candidate.name} replied`;
}

/** "by email · 9:38 AM", beside the title. */
export function replyVia(
    r: Pick<Reply, "channel" | "received_at">,
    now: Date = new Date(),
): string {
    const via = r.channel === "linkedin" ? "on LinkedIn" : "by email";
    const at = r.received_at ? whenLabel(r.received_at, now) : "";
    return at ? `${via} · ${at}` : via;
}

/** The footer's status line. */
export function replyStatusLine(
    r: Pick<Reply, "state" | "answer" | "candidate" | "intent" | "problem" | "channel">,
    now: Date = new Date(),
): { text: string; tone: "good" | "bad" | "neutral" | "need" } {
    const name = firstName(r.candidate.name) || r.candidate.name;
    const answer = answerOf(r);
    if (r.state === "reading")
        return { text: `Parley is reading ${name}'s reply.`, tone: "neutral" };
    if (r.state === "taken_over") {
        return {
            text: `You took over. Parley stopped follow-ups to ${name} and won't answer for you.`,
            tone: "neutral",
        };
    }
    if (r.state === "not_now")
        return { text: `Marked not now. Parley won't follow up with ${name}.`, tone: "neutral" };
    if (r.state === "closed") {
        if (r.intent === "opt_out")
            return {
                text: `${name} asked not to be contacted again. Their address is on your never-contact list.`,
                tone: "neutral",
            };
        return { text: `Parley won't follow up with ${name}.`, tone: "neutral" };
    }
    if (r.state === "answered" && answer) {
        if (answer.status === "sent") {
            const at = answer.sent_at ? whenLabel(answer.sent_at, now) : "";
            const what =
                r.channel === "linkedin" ? "Answer marked sent on LinkedIn" : "Answer sent";
            return { text: at ? `${what} ${atPhrase(at)}` : what, tone: "good" };
        }
        if (r.problem) return { text: `Approved. ${r.problem}`, tone: "bad" };
        if (answer.held === "paused") return { text: `Approved. ${PAUSED}`, tone: "neutral" };
        if (answer.due_at && new Date(answer.due_at).getTime() > now.getTime()) {
            const why = answer.held ? HELD_REASONS[answer.held] : undefined;
            return {
                text: `Approved.${why ? ` ${why}` : ""} Sends ${atPhrase(whenLabel(answer.due_at, now))}.`,
                tone: "good",
            };
        }
        return { text: "Approved. Sending shortly.", tone: "good" };
    }
    if (r.problem) return { text: r.problem, tone: "bad" };
    if (answer?.status === "failed")
        return { text: "The answer didn't send. Check it and send it again.", tone: "bad" };
    if (!answer)
        return {
            text: `Parley didn't draft an answer. Write one here, or take over and reply to ${name} yourself.`,
            tone: "need",
        };
    if (r.channel === "linkedin")
        return {
            text: `Copy the answer, send it to ${name} on LinkedIn, then mark it sent.`,
            tone: "need",
        };
    return {
        text: `Parley stopped the follow-ups to ${name}. The answer waits for you.`,
        tone: "need",
    };
}

interface AnswerEdit {
    subject: string;
    body: string;
}

export interface AnswerEditErrors {
    subject?: string;
    body?: string;
}

/** What's wrong with an edited answer; empty when it can be saved. A reply on the same email
    thread keeps its subject, so only a non-empty one is checked. */
export function answerEditErrors(edit: AnswerEdit): AnswerEditErrors {
    const errors: AnswerEditErrors = {};
    if (edit.subject.trim().length > SUBJECT_MAX)
        errors.subject = `Keep the subject under ${String(SUBJECT_MAX)} characters.`;
    const body = edit.body.trim();
    if (!body)
        errors.body = "The answer is empty. Write something, or take over and reply yourself.";
    else if (body.length > BODY_MAX) errors.body = "This answer is too long to send. Shorten it.";
    return errors;
}

/** The args `edit_answer` sends: only what changed, trimmed. Null when nothing changed. */
export function answerEditArgs(
    channel: Reply["channel"],
    before: AnswerEdit,
    after: AnswerEdit,
): Record<string, string> | null {
    const args: Record<string, string> = {};
    const body = after.body.trim();
    if (body !== before.body.trim()) args.body = body;
    if (channel === "email") {
        const subject = after.subject.trim();
        if (subject && subject !== before.subject.trim()) args.subject = subject;
    }
    return Object.keys(args).length ? args : null;
}
