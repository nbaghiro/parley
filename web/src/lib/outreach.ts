/* A person's timeline across searches, from `GET /api/people/{id}/timeline`: everything sent,
   received and scheduled, oldest first, and what's still waiting on the recruiter. */

import type { PersonDetail, TimelineItem } from "@/lib/api/people";

type TimelineMessage = TimelineItem["message"];

const WAITING = new Set(["draft", "failed", "approved", "sending"]);

/** Outbound messages not sent yet: drafts, approved ones waiting for their time, failed sends. */
export function waitingDrafts(items: readonly TimelineItem[]): TimelineItem[] {
    return items.filter((i) => i.message.direction === "out" && WAITING.has(i.message.status));
}

/** The person's latest reply, whose reply card sits under the timeline; null before they reply. */
export function latestReply(items: readonly TimelineItem[]): TimelineItem | null {
    const replies = items.filter((i) => i.message.direction === "in");
    return replies.at(-1) ?? null;
}

/** "Nov 20" (or "Nov 20, 2025" in another year). */
export function shortDate(iso: string | null | undefined, now: Date = new Date()): string {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    const opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" };
    if (date.getFullYear() !== now.getFullYear()) opts.year = "numeric";
    return date.toLocaleDateString("en-US", opts);
}

/** "Thu 9:00 AM" for a time this week, otherwise "Nov 20, 9:00 AM". */
export function whenLabel(iso: string | null | undefined, now: Date = new Date()): string {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    const time = date.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
    const days = Math.abs(date.getTime() - now.getTime()) / 86_400_000;
    if (days < 6) return `${date.toLocaleDateString("en-US", { weekday: "short" })} ${time}`;
    return `${shortDate(iso, now)}, ${time}`;
}

/** The one line a row shows: the subject, or the start of the body. */
export function historyLine(m: Pick<TimelineMessage, "subject" | "body">, max = 90): string {
    const subject = m.subject?.trim() ?? "";
    const text = subject || m.body.replace(/\s+/g, " ").trim();
    return text.length > max ? `${text.slice(0, max - 1).trimEnd()}…` : text;
}

/** Who a row is from: the person's first name for a reply, Parley or "You" for what was sent. */
export function historyWho(
    m: Pick<TimelineMessage, "direction" | "author">,
    firstName: string,
): string {
    if (m.direction === "in") return firstName || "They";
    return m.author === "you" ? "You" : "Parley";
}

/** Whether a pause holds an approved email: the person's, their search's or the whole account's.
    The time it carries then is only when Parley looks again. */
export function heldByPause(
    m: Pick<TimelineMessage, "status" | "candidate_id">,
    candidates: readonly Pick<
        PersonDetail["candidates"][number],
        "candidate_id" | "paused" | "search_status"
    >[],
    accountPaused: boolean,
): boolean {
    if (m.status !== "approved") return false;
    if (accountPaused) return true;
    const c = candidates.find((c) => c.candidate_id === m.candidate_id);
    return c !== undefined && (c.paused || c.search_status === "paused");
}

/** Where a message stands, in a few words: "Sent Nov 20", "Sends Thu 9:00 AM", "Draft". `held`
    is set when a pause holds it (`heldByPause`). */
export function statusLine(m: TimelineMessage, now: Date = new Date(), held = false): string {
    switch (m.status) {
        case "received":
            return `Replied ${shortDate(m.sent_at ?? m.created_at, now)}`;
        case "sent":
            return `Sent ${shortDate(m.sent_at ?? m.created_at, now)}`;
        case "approved":
            if (held) return "Approved, paused";
            // Once its time has come it goes after the grace period, which the next step names.
            return m.due_at && Date.parse(m.due_at) > now.getTime()
                ? `Sends ${whenLabel(m.due_at, now)}`
                : "Approved, sending soon";
        case "sending":
            return "Sending";
        case "draft":
            return "Draft, waiting for you";
        case "failed":
            return "Didn't send";
        case "cancelled":
            return "Cancelled";
    }
}

/** When a row happened, for ordering: sent or received, then due, then created. */
export function timeOf(m: Pick<TimelineMessage, "sent_at" | "due_at" | "created_at">): string {
    return m.sent_at ?? m.due_at ?? m.created_at;
}
