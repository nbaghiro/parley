/* The reply card's logic (plan 5, M5): reading its data, what the recruiter can do with it now,
   and the labels it shows.

   Data, from GET /api/cards for `reply:message:<id>` (the id is the candidate's inbound message):
     {message_id, search_id, search_title?, candidate: {id, name, fit?, title?, company?, stage?},
      channel: "email" | "linkedin", received_at, subject?, body, intent, summary,
      answer: {message_id, channel?, subject?, body, status, due_at?, sent_at?, from?} | null,
      handoff?: the hand-off rule the reply matched (a string, or {reason}) | null,
      other_sender?: the address it came from when that isn't the candidate's own | null,
      state?: "open" | "answered" | "taken_over" | "not_now" | "closed",
      can_send_answer?, can_edit_answer?, can_take_over?, can_not_now?}
   Actions: send_answer, edit_answer {subject?, body}, take_over, not_now. The `can_*` flags win
   over what the web app works out here.

   The answer draft is a message with status draft; send_answer approves it and the worker sends
   it after the send checks, like any approved draft. */

import { BODY_MAX, HELD_REASONS, SUBJECT_MAX, atPhrase, whenLabel, type DraftStatus } from "./draft";
import { toFit, type Stage } from "./people";

export type Intent = "interested" | "question" | "not_now" | "decline" | "opt_out";
export type ReplyState = "open" | "answered" | "taken_over" | "not_now" | "closed";
export type ReplyChannel = "email" | "linkedin";

export type ReplyAnswer = {
  messageId: string;
  subject: string;
  body: string;
  status: DraftStatus;
  dueAt: string | null;
  sentAt: string | null;
  from: string | null;
  /** What an approved answer is waiting on while the worker holds it (see the draft card). */
  held: string | null;
};

export type ReplyCan = { send: boolean; edit: boolean; takeOver: boolean; notNow: boolean };

export type ReplyData = {
  messageId: string;
  searchId: string;
  searchTitle: string;
  candidate: { id: string; name: string; fit: number | null; role: string; stage: Stage | null };
  channel: ReplyChannel;
  receivedAt: string | null;
  subject: string;
  body: string;
  intent: Intent | null;
  summary: string;
  answer: ReplyAnswer | null;
  /** The hand-off rule this reply matched, so Parley left it to the recruiter. */
  handoff: string;
  state: ReplyState;
  /** Why the answer can't send as things stand, from the API. */
  problem: string;
  /** Parley couldn't read the reply (a notice offers to read it again). */
  readingFailed: boolean;
  /** Someone other than the candidate wrote it (a colleague, someone copied in), so Parley
      didn't act on it. Empty when the candidate wrote it. */
  otherSender: string;
  allowed: Partial<ReplyCan>;
};

const INTENTS: readonly Intent[] = ["interested", "question", "not_now", "decline", "opt_out"];
const STATES: readonly ReplyState[] = ["open", "answered", "taken_over", "not_now", "closed"];
const DRAFT_STATUSES: readonly DraftStatus[] = ["draft", "approved", "sending", "sent", "failed", "cancelled"];
const STAGES: readonly Stage[] = ["new", "approved", "skipped", "contacted", "replied", "interested", "declined", "handed_off"];

function obj(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function toAnswer(raw: unknown): ReplyAnswer | null {
  if (typeof raw === "string") {
    return raw.trim() ? { messageId: "", subject: "", body: raw, status: "draft", dueAt: null, sentAt: null, from: null, held: null } : null;
  }
  const a = obj(raw);
  if (Object.keys(a).length === 0) return null;
  const body = str(a.body);
  const status = DRAFT_STATUSES.includes(a.status as DraftStatus) ? (a.status as DraftStatus) : "draft";
  if (!body && status === "draft") return null;
  return {
    messageId: str(a.message_id) || str(a.id),
    subject: str(a.subject),
    body,
    status,
    dueAt: str(a.due_at) || null,
    sentAt: str(a.sent_at) || null,
    from: str(a.from) || str(a.from_address) || null,
    held: str(a.held) || null,
  };
}

/** What has happened to the reply, when the API doesn't say. */
function stateFrom(intent: Intent | null, answer: ReplyAnswer | null, stage: Stage | null): ReplyState {
  if (stage === "handed_off") return "taken_over";
  if (answer && (answer.status === "approved" || answer.status === "sent")) return "answered";
  if (intent === "opt_out" || stage === "declined") return "closed";
  if (intent === "not_now" && !answer) return "not_now";
  return "open";
}

export function toReplyData(data: unknown, ref: string): ReplyData {
  const d = obj(data);
  const c = obj(d.candidate);
  const intentRaw = str(d.intent);
  const intent = INTENTS.includes(intentRaw as Intent) ? (intentRaw as Intent) : null;
  const answer = toAnswer(d.answer ?? d.answer_draft ?? d.draft);
  const stageRaw = str(c.stage) || str(d.stage);
  const stage = STAGES.includes(stageRaw as Stage) ? (stageRaw as Stage) : null;
  const handoffRaw = d.handoff ?? d.handed_off ?? null;
  const handoff = typeof handoffRaw === "string" ? handoffRaw : str(obj(handoffRaw).reason) || str(obj(handoffRaw).rule);
  const title = str(c.title);
  const company = str(c.company);
  const stateRaw = str(d.state) || str(d.handled);
  return {
    messageId: str(d.message_id) || str(d.id) || ref.split(":")[1] || "",
    searchId: str(d.search_id),
    searchTitle: str(d.search_title),
    candidate: {
      id: str(c.id) || str(d.candidate_id),
      name: str(c.name) || str(d.candidate_name) || "This person",
      fit: toFit(c.fit ?? d.fit),
      role: title && company ? `${title} at ${company}` : title || company,
      stage,
    },
    channel: d.channel === "linkedin" ? "linkedin" : "email",
    receivedAt: str(d.received_at) || str(d.created_at) || null,
    subject: str(d.subject),
    body: str(d.body),
    intent,
    summary: str(d.summary),
    answer,
    handoff,
    state: STATES.includes(stateRaw as ReplyState) ? (stateRaw as ReplyState) : stateFrom(intent, answer, stage),
    problem: str(d.problem),
    readingFailed: d.reading_failed === true,
    otherSender: str(d.other_sender),
    allowed: allowedOf(d),
  };
}

const FLAGS: Record<keyof ReplyCan, string> = {
  send: "can_send_answer",
  edit: "can_edit_answer",
  takeOver: "can_take_over",
  notNow: "can_not_now",
};

function allowedOf(d: Record<string, unknown>): Partial<ReplyCan> {
  const out: Partial<ReplyCan> = {};
  for (const [k, flag] of Object.entries(FLAGS) as [keyof ReplyCan, string][]) {
    if (typeof d[flag] === "boolean") out[k] = d[flag] as boolean;
  }
  return out;
}

/* ---------- what the recruiter can do ---------- */

/** An open reply with an answer drafted can be sent or edited. Taking over and "not now" are
    there while the reply is open, whether or not Parley drafted an answer. The API also lets the
    recruiter write an answer when Parley didn't draft one (`can_edit_answer` with no answer).
    Once the reply is answered, taken over or closed, nothing more happens on the card. */
export function replyCan(r: Pick<ReplyData, "state" | "answer" | "intent"> & { allowed?: Partial<ReplyCan> }): ReplyCan {
  const open = r.state === "open";
  const draft = r.answer !== null && (r.answer.status === "draft" || r.answer.status === "failed");
  const own: ReplyCan = {
    send: open && draft && r.answer!.body.trim() !== "",
    edit: open && draft,
    takeOver: open,
    notNow: open && r.intent !== "opt_out" && r.intent !== "decline",
  };
  if (!open) return { send: false, edit: false, takeOver: false, notNow: false };
  return { ...own, ...(r.allowed ?? {}) };
}

/** Amber only while the reply waits on the recruiter. */
export function replyNeedsYou(r: Pick<ReplyData, "state">): boolean {
  return r.state === "open";
}

/* ---------- labels ---------- */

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
export function replyTitle(r: Pick<ReplyData, "candidate">): string {
  return `${r.candidate.name} replied`;
}

/** "by email · 9:38 AM", beside the title. */
export function replyVia(r: Pick<ReplyData, "channel" | "receivedAt">, now: Date = new Date()): string {
  const via = r.channel === "linkedin" ? "on LinkedIn" : "by email";
  const at = r.receivedAt ? whenLabel(r.receivedAt, now) : "";
  return at ? `${via} · ${at}` : via;
}

function first(name: string): string {
  return name.trim().split(/\s+/)[0] || name;
}

/** The footer's status line. */
export function replyStatusLine(
  r: Pick<ReplyData, "state" | "answer" | "candidate" | "handoff" | "intent" | "problem" | "channel"> & { readingFailed?: boolean; otherSender?: string },
  now: Date = new Date(),
): { text: string; tone: "good" | "bad" | "neutral" | "need" } {
  const name = first(r.candidate.name);
  if (r.state === "taken_over") {
    return { text: `You took over. Parley stopped follow-ups to ${name} and won't answer for you.`, tone: "neutral" };
  }
  if (r.state === "not_now") return { text: `Marked not now. Parley won't follow up with ${name}.`, tone: "neutral" };
  if (r.state === "closed") {
    if (r.intent === "opt_out") return { text: `${name} asked not to be contacted again. Their address is on your never-contact list.`, tone: "neutral" };
    return { text: `Parley won't follow up with ${name}.`, tone: "neutral" };
  }
  if (r.state === "answered" && r.answer) {
    if (r.answer.status === "sent") {
      const at = r.answer.sentAt ? whenLabel(r.answer.sentAt, now) : "";
      const what = r.channel === "linkedin" ? "Answer marked sent on LinkedIn" : "Answer sent";
      return { text: at ? `${what} ${atPhrase(at)}` : what, tone: "good" };
    }
    if (r.problem) return { text: `Approved. ${r.problem}`, tone: "bad" };
    if (r.answer.dueAt && new Date(r.answer.dueAt).getTime() > now.getTime()) {
      const why = r.answer.held ? HELD_REASONS[r.answer.held] : undefined;
      return { text: `Approved.${why ? ` ${why}` : ""} Sends ${atPhrase(whenLabel(r.answer.dueAt, now))}.`, tone: "good" };
    }
    return { text: "Approved. Sending shortly.", tone: "good" };
  }
  if (r.problem) return { text: r.problem, tone: "bad" };
  if (r.answer?.status === "failed") return { text: "The answer didn't send. Check it and send it again.", tone: "bad" };
  if (r.otherSender && !r.answer) {
    return { text: `This came from ${r.otherSender}, not ${name}, so Parley didn't act on it. Write an answer, or take over.`, tone: "need" };
  }
  if (r.handoff) return { text: `Handed to you because ${name} ${r.handoff.replace(/\.$/, "")}.`, tone: "need" };
  if (r.readingFailed && !r.answer) return { text: `Parley couldn't read this reply. Write an answer, or take over and reply to ${name} yourself.`, tone: "need" };
  if (!r.answer) return { text: `Parley didn't draft an answer. Write one here, or take over and reply to ${name} yourself.`, tone: "need" };
  if (r.channel === "linkedin") return { text: `Copy the answer, send it to ${name} on LinkedIn, then mark it sent.`, tone: "need" };
  return { text: `Follow-ups to ${name} are paused while you reply`, tone: "need" };
}

/* ---------- editing ---------- */

export type AnswerEdit = { subject: string; body: string };
export type AnswerEditErrors = { subject?: string; body?: string };

/** What's wrong with an edited answer; empty when it can be saved. A reply on the same email
    thread keeps its subject, so only a non-empty one is checked. */
export function answerEditErrors(edit: AnswerEdit): AnswerEditErrors {
  const errors: AnswerEditErrors = {};
  if (edit.subject.trim().length > SUBJECT_MAX) errors.subject = `Keep the subject under ${SUBJECT_MAX} characters.`;
  const body = edit.body.trim();
  if (!body) errors.body = "The answer is empty. Write something, or take over and reply yourself.";
  else if (body.length > BODY_MAX) errors.body = "This answer is too long to send. Shorten it.";
  return errors;
}

/** The args `edit_answer` sends: only what changed, trimmed. Null when nothing changed. */
export function answerEditArgs(channel: ReplyChannel, before: AnswerEdit, after: AnswerEdit): Record<string, string> | null {
  const args: Record<string, string> = {};
  const body = after.body.trim();
  if (body !== before.body.trim()) args.body = body;
  if (channel === "email") {
    const subject = after.subject.trim();
    if (subject && subject !== before.subject.trim()) args.subject = subject;
  }
  return Object.keys(args).length ? args : null;
}

/** The reply card's key for an inbound message. */
export function replyKey(messageId: string): string {
  return `reply:message:${messageId}`;
}
