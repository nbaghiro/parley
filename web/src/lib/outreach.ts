/* A candidate's outreach, from `GET /api/messages?candidate={id}`: the drafts still waiting (shown
   as draft cards in the candidate sheet) and what has already gone back and forth. */

import type { Message } from "@/lib/api/conversation";

const OUTBOUND_WAITING = new Set(["draft", "failed", "approved"]);

function outbound(m: Message): boolean {
  return (m.channel === "email" || m.channel === "linkedin") && m.speaker !== "candidate" && m.speaker !== "user";
}

/** Drafts, failed sends and approved messages not yet sent, oldest first, as their card refs. */
export function waitingDrafts(messages: readonly Message[]): Message[] {
  return messages.filter((m) => outbound(m) && OUTBOUND_WAITING.has(m.status ?? "") && !m.sent_at);
}

/** Sent messages and the candidate's replies, oldest first. */
export function history(messages: readonly Message[]): Message[] {
  return messages.filter((m) => (m.channel === "email" || m.channel === "linkedin") && (m.speaker === "candidate" || (outbound(m) && (m.status === "sent" || !!m.sent_at))));
}

/** "Nov 20" (or "Nov 20, 2025" in another year) for a history row. */
export function shortDate(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" };
  if (date.getFullYear() !== now.getFullYear()) opts.year = "numeric";
  return date.toLocaleDateString("en-US", opts);
}

/** The one line a history row shows: the subject, or the start of the body. */
export function historyLine(m: Pick<Message, "subject" | "body">, max = 90): string {
  const text = m.subject?.trim() || m.body.replace(/\s+/g, " ").trim();
  return text.length > max ? `${text.slice(0, max - 1).trimEnd()}…` : text;
}

/** "You", "Maya" or "Parley" beside a history row. Sent messages read as the recruiter's own. */
export function historyWho(m: Pick<Message, "speaker">, candidateFirstName: string): string {
  return m.speaker === "candidate" ? candidateFirstName || "Them" : "You";
}
