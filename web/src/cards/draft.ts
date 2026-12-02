/* The draft card's logic (plan 5, M4): reading its data, what the recruiter can do with it right
   now, the labels it shows, and the checks an edit has to pass before it's sent.

   Data, from GET /api/cards for `draft:message:<id>`:
     {message_id, search_id, candidate: {id, name, fit, linkedin?}, channel: "email" | "linkedin",
      step?: "Intro" | "Follow-up" | ..., from: address | null, to?: address, subject, body,
      status: "draft" | "approved" | "sent" | "failed", due_at, sent_at?, opened_at?, problem?,
      held?: what an approved email is waiting on ("quiet_hours", "daily_limit", "gmail", ...)}
   Actions: approve, edit {subject?, body}, discard; LinkedIn: copy_open, mark_sent. The API also
   sends `can_approve`, `can_edit`, `can_discard`, `can_copy_open` and `can_mark_sent`, which
   win over what the web app works out (a closed search, a send check that would fail).

   Cards arrive as loose JSON, so every reader checks what it reads and falls back to an empty
   value, the same way the people and person cards do. */

import { EMAIL_LABELS, toFit, type EmailStatus } from "./people";

export type DraftChannel = "email" | "linkedin";
export type DraftStatus = "draft" | "approved" | "sending" | "sent" | "failed" | "cancelled";

export type DraftData = {
  messageId: string;
  searchId: string;
  candidate: { id: string; name: string; fit: number | null; linkedin: string | null; emailStatus: EmailStatus | null };
  channel: DraftChannel;
  /** "Intro", "Follow-up", or the sequence step's label. */
  step: string;
  /** The Gmail address it sends from; null while Gmail isn't connected. */
  from: string | null;
  to: string | null;
  subject: string;
  body: string;
  status: DraftStatus;
  dueAt: string | null;
  sentAt: string | null;
  /** When the recruiter last copied a LinkedIn note and opened the profile. */
  openedAt: string | null;
  /** Why it can't send as things stand (a send check that would fail), or why a failed one
      didn't send, from the API. */
  problem: string;
  /** What an approved email is waiting on while the worker holds it, or null. */
  held: string | null;
  /** Why the Guard held back a message that would have sent without approval, or null. */
  guard: string | null;
  /** What the API allows right now, when it says. */
  allowed: Partial<DraftCan>;
};

/** LinkedIn caps a connection request note at 300 characters. */
export const LINKEDIN_NOTE_MAX = 300;
export const SUBJECT_MAX = 200;
export const BODY_MAX = 10_000;

function obj(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

const STATUSES: readonly DraftStatus[] = ["draft", "approved", "sending", "sent", "failed", "cancelled"];

export function toDraftData(data: unknown, ref: string): DraftData {
  const d = obj(data);
  const c = obj(d.candidate);
  const channel: DraftChannel = d.channel === "linkedin" ? "linkedin" : "email";
  const status = STATUSES.includes(d.status as DraftStatus) ? (d.status as DraftStatus) : "draft";
  const from = str(d.from) || str(d.from_address) || str(d.sender);
  return {
    messageId: str(d.message_id) || str(d.id) || ref.split(":")[1] || "",
    searchId: str(d.search_id),
    candidate: {
      id: str(c.id) || str(d.candidate_id),
      name: str(c.name) || str(d.candidate_name) || "this person",
      fit: toFit(c.fit ?? d.fit),
      linkedin: str(c.linkedin) || str(d.linkedin) || null,
      emailStatus: EMAIL_STATUSES.includes(c.email_status as EmailStatus) ? (c.email_status as EmailStatus) : null,
    },
    channel,
    step: str(d.step) || str(d.label),
    from: from || null,
    to: str(d.to) || str(d.to_address) || null,
    subject: str(d.subject),
    body: str(d.body),
    status,
    dueAt: str(d.due_at) || null,
    sentAt: str(d.sent_at) || null,
    openedAt: str(d.opened_at) || null,
    problem: str(d.problem),
    held: str(d.held) || null,
    guard: str(d.guard) || null,
    allowed: allowedOf(d),
  };
}

const EMAIL_STATUSES: readonly EmailStatus[] = ["verified", "found", "risky", "invalid", "missing"];

const FLAGS: Record<keyof DraftCan, string> = {
  approve: "can_approve",
  edit: "can_edit",
  discard: "can_discard",
  copyOpen: "can_copy_open",
  markSent: "can_mark_sent",
  cancel: "can_cancel",
};

function allowedOf(d: Record<string, unknown>): Partial<DraftCan> {
  const out: Partial<DraftCan> = {};
  for (const [k, flag] of Object.entries(FLAGS) as [keyof DraftCan, string][]) {
    if (typeof d[flag] === "boolean") out[k] = d[flag] as boolean;
  }
  return out;
}

/* ---------- what the recruiter can do ---------- */

export type DraftCan = { approve: boolean; edit: boolean; discard: boolean; copyOpen: boolean; markSent: boolean; cancel: boolean };

const NOTHING: DraftCan = { approve: false, edit: false, discard: false, copyOpen: false, markSent: false, cancel: false };

/** Email drafts are approved and then sent after a short grace period; LinkedIn notes are copied,
    sent by the recruiter on LinkedIn, then marked sent. Nothing can change once a message has
    gone. An approved email can be cancelled until it sends, which puts it back to a draft. */
export function draftCan(d: Pick<DraftData, "channel" | "status" | "from" | "candidate"> & { allowed?: Partial<DraftCan> }): DraftCan {
  const open = d.status === "draft" || d.status === "failed";
  const pending = open || d.status === "approved";
  const own: DraftCan =
    d.channel === "linkedin"
      ? { approve: false, edit: open, discard: open, copyOpen: open, markSent: open, cancel: false }
      : { approve: open && d.from !== null, edit: open, discard: open, copyOpen: false, markSent: false, cancel: pending && !open };
  const merged = { ...own, ...(d.allowed ?? {}) };
  // Whatever the API says, nothing changes once it has gone or is going, and a profile only
  // opens when its URL is a safe LinkedIn one.
  if (d.status === "sent" || d.status === "cancelled" || d.status === "sending") return NOTHING;
  return {
    ...merged,
    approve: merged.approve && d.channel === "email",
    copyOpen: merged.copyOpen && d.channel === "linkedin" && linkedinHref(d.candidate.linkedin) !== null,
    markSent: merged.markSent && d.channel === "linkedin",
  };
}

/** "verified" beside the address an email goes to. */
export function emailNote(status: EmailStatus | null): string {
  if (status === "verified") return "verified";
  if (status === "risky") return EMAIL_LABELS.risky.toLowerCase();
  if (status === "invalid") return EMAIL_LABELS.invalid.toLowerCase();
  return "";
}

/** Amber only while the draft waits on the recruiter. */
export function draftNeedsYou(d: Pick<DraftData, "status">): boolean {
  return d.status === "draft" || d.status === "failed";
}

/* ---------- labels ---------- */

/** "Intro email to Priya Natarajan", "LinkedIn note to Maya Okafor". */
export function draftTitle(d: Pick<DraftData, "channel" | "step" | "candidate">): string {
  const step = d.step.trim();
  if (d.channel === "linkedin") {
    const label = step && !/linkedin/i.test(step) ? `LinkedIn ${step.toLowerCase()}` : step || "LinkedIn note";
    return `${label} to ${d.candidate.name}`;
  }
  const label = step ? (/email/i.test(step) ? step : `${step} email`) : "Email";
  return `${label} to ${d.candidate.name}`;
}

/** The line beside the title: where it goes out from. */
export function draftVia(d: Pick<DraftData, "channel" | "from">): string {
  if (d.channel === "linkedin") return "you send it on LinkedIn";
  return d.from ? `from ${d.from}` : "Gmail not connected";
}

function sameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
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

/** Why an approved email is being held, by the send check that held it (api/app/checks.py). */
export const HELD_REASONS: Record<string, string> = {
  quiet_hours: "It's within your quiet hours.",
  daily_limit: "Today's sending limit is reached.",
  gmail: "It's waiting for Gmail.",
  gmail_limit: "Gmail's sending limit for your account is reached, so Parley will try again later.",
  address: "Parley couldn't check the address yet.",
  retry: "Gmail didn't answer, so Parley will try again.",
  schedule: "It goes on its day in the sequence.",
};

/** The footer's status line. */
export function draftStatusLine(
  d: Pick<DraftData, "channel" | "status" | "dueAt" | "sentAt" | "from" | "problem"> & { openedAt?: string | null; held?: string | null; guard?: string | null },
  now: Date = new Date(),
): { text: string; tone: "good" | "bad" | "neutral" | "need" } {
  if (d.status === "sent") {
    const at = d.sentAt ? whenLabel(d.sentAt, now) : "";
    if (d.channel === "linkedin") return { text: at ? `Marked sent ${atPhrase(at)}` : "Marked sent", tone: "good" };
    return { text: at ? `Sent ${atPhrase(at)}` : "Sent", tone: "good" };
  }
  if (d.status === "cancelled") return { text: "Discarded. Nothing was sent.", tone: "neutral" };
  if (d.status === "sending") return { text: "Sending now.", tone: "good" };
  if (d.status === "approved") {
    // Something that would stop it now (Gmail needs reconnecting, say) comes first.
    if (d.problem) return { text: `Approved. ${d.problem}`, tone: "bad" };
    if (d.dueAt && new Date(d.dueAt).getTime() > now.getTime()) {
      const why = d.held ? HELD_REASONS[d.held] : undefined;
      return { text: `Approved.${why ? ` ${why}` : ""} Sends ${atPhrase(whenLabel(d.dueAt, now))}. Cancel stops it.`, tone: "good" };
    }
    return { text: "Approved. Sending after a short grace period. Cancel stops it.", tone: "good" };
  }
  if (d.status === "failed") return { text: d.problem || "This didn't send. Check it and approve it again.", tone: "bad" };
  if (d.problem) return { text: d.problem, tone: "bad" };
  if (d.guard) return { text: `Parley held this back for you to read. ${d.guard}`, tone: "need" };
  if (d.channel === "email" && !d.from) return { text: "Connect Gmail in Settings to send this.", tone: "bad" };
  if (d.channel === "linkedin") {
    if (d.openedAt) {
      const at = whenLabel(d.openedAt, now);
      return { text: at ? `Opened ${atPhrase(at)}. Mark it sent once it's gone.` : "Mark it sent once it's gone.", tone: "need" };
    }
    return { text: "You send this one on LinkedIn.", tone: "need" };
  }
  return { text: "Waiting for your approval", tone: "need" };
}

/** "at 2:30 PM" or "tomorrow at 8:30 AM", whichever reads right after a verb. */
export function atPhrase(when: string): string {
  return /^(tomorrow|[A-Z][a-z]{2} \d)/.test(when) ? when : `at ${when}`;
}

/* ---------- editing ---------- */

export type DraftEdit = { subject: string; body: string };
export type DraftEditErrors = { subject?: string; body?: string };

/** What's wrong with an edit, field by field; empty when it can be saved. */
export function draftEditErrors(channel: DraftChannel, edit: DraftEdit): DraftEditErrors {
  const errors: DraftEditErrors = {};
  const subject = edit.subject.trim();
  const body = edit.body.trim();
  if (channel === "email") {
    if (!subject) errors.subject = "Add a subject line.";
    else if (subject.length > SUBJECT_MAX) errors.subject = `Keep the subject under ${SUBJECT_MAX} characters.`;
  }
  if (!body) errors.body = "The message is empty. Write something or discard the draft.";
  else if (channel === "linkedin" && body.length > LINKEDIN_NOTE_MAX) {
    errors.body = `LinkedIn notes are limited to ${LINKEDIN_NOTE_MAX} characters. This one has ${body.length}.`;
  } else if (body.length > BODY_MAX) errors.body = "This message is too long to send. Shorten it.";
  return errors;
}

/** The args `edit` sends: only what changed, trimmed. Null when nothing changed. */
export function editArgs(channel: DraftChannel, before: DraftEdit, after: DraftEdit): Record<string, string> | null {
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
  return { text: `${n} of ${LINKEDIN_NOTE_MAX}`, over: n > LINKEDIN_NOTE_MAX };
}

/* ---------- LinkedIn ---------- */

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

/** The draft card's key for a message. */
export function draftKey(messageId: string): string {
  return `draft:message:${messageId}`;
}
