/* The people and person cards' logic (plan 5): reading their data, which stage moves the
   recruiter can make from a card (the API's stage.MOVES), and the labels each part shows.

   Cards reach the registry as loose JSON (a card in a stream or an old message may predate a
   field), so every reader here checks what it reads and falls back to a sensible empty value.
   The field types themselves come from the API's schema (`make gen-api`). */

import type { Schema } from "@/lib/api/client";

export type Stage = "new" | "approved" | "skipped" | "contacted" | "replied" | "interested" | "declined" | "handed_off";
export type VerdictResult = "met" | "partial" | "missed";
/** The API's `reach.email_status`: derived from the address until M4 verifies it. */
export type EmailStatus = Schema<"Reach">["email_status"];

export type Reach = {
  email: string | null;
  emailStatus: EmailStatus;
  linkedin: string | null;
};

export type PersonRow = {
  id: string;
  name: string;
  title: string;
  company: string;
  years: number | null;
  location: string;
  /** Null until the person has been scored against the rubric. */
  fit: number | null;
  proposed: boolean;
  reason: string;
  stage: Stage;
  reach: Reach;
};

export type PeopleData = {
  searchId: string;
  filter: string;
  title: string;
  total: number;
  /** The fit line people are proposed at, when the card says. */
  line: number | null;
  /** The search is closed: its people can be read and opened, but not decided on. */
  closed: boolean;
  rows: PersonRow[];
};

/** `result` is null for a rubric line the person hasn't been scored on. */
export type Verdict = { line: string; result: VerdictResult | null; evidence: string; weight: number | null };
export type CareerItem = { from: string; to: string | null; title: string; company: string; detail: string };
export type Origin = { kind: string; fetchedAt: string | null };

export type NextStepKind = "send" | "wait_reply" | "wait_you" | "check_in" | "none";

export type PersonData = {
  id: string;
  /** The human behind this candidate, the same across searches. */
  personId: string;
  searchId: string;
  searchTitle: string;
  name: string;
  title: string;
  company: string;
  location: string;
  years: number | null;
  summary: string;
  reason: string;
  skills: string[];
  /** Null until the person has been scored against the rubric. */
  fit: number | null;
  line: number | null;
  stage: Stage;
  proposed: boolean;
  /** Which decisions the API allows right now (none on a closed search). `resolve` marks a
      handed-off person done, which takes them off Needs you. */
  /** `logReply`: they've been written to, so a reply they sent on LinkedIn can be added. */
  can: {
    approve: boolean;
    skip: boolean;
    undo: boolean;
    resolve: boolean;
    logReply: boolean;
    pause: boolean;
    resume: boolean;
    sendNow: boolean;
    cancel: boolean;
    takeOver: boolean;
  };
  /** "Follow-up 2 sends Thu 9:00 unless Priya replies", or empty when nothing is planned. */
  nextStepLine: string;
  nextStepKind: NextStepKind;
  /** The approved message waiting to send, which Edit and Cancel act on. */
  waitingMessageId: string | null;
  paused: boolean;
  doNotContact: string | null;
  /** Why Parley handed them over, while the hand-off is open. */
  handoffWhy: string;
  searchClosed: boolean;
  verdicts: Verdict[];
  career: CareerItem[];
  reach: Reach;
  origin: Origin;
};

const STAGES: readonly Stage[] = ["new", "approved", "skipped", "contacted", "replied", "interested", "declined", "handed_off"];

/** The moves the API allows (api/app/stage.py, plan 4.3). The cards only offer approve and skip. */
export const MOVES: Record<Stage, readonly Stage[]> = {
  new: ["approved", "skipped", "declined"],
  approved: ["new", "skipped", "contacted", "declined"],
  skipped: ["new", "approved", "declined"],
  contacted: ["replied", "interested", "handed_off", "declined"],
  replied: ["contacted", "interested", "handed_off", "declined"],
  interested: ["handed_off", "declined"],
  handed_off: ["declined"],
  declined: [],
};

export function canMove(from: Stage, to: Stage): boolean {
  return MOVES[from].includes(to);
}

/** What each card decision does to the stage (api/app/candidates.py): undo puts an approved or
    skipped person back to waiting. */
export function canDecide(stage: Stage, decision: "approve" | "skip" | "undo"): boolean {
  if (decision === "approve") return stage === "new" || stage === "skipped";
  if (decision === "skip") return stage === "new" || stage === "approved";
  return stage === "approved" || stage === "skipped";
}

export const STAGE_LABELS: Record<Stage, string> = {
  new: "New",
  approved: "Approved",
  skipped: "Skipped",
  contacted: "Contacted",
  replied: "Replied",
  interested: "Interested",
  declined: "Declined",
  handed_off: "Handed off",
};

export const DO_NOT_CONTACT_LABELS: Record<string, string> = {
  opted_out: "Unsubscribed. Parley won't contact them again.",
  bounced: "Their address bounced. Parley won't email them again.",
  complained: "Marked an email as spam. Parley won't contact them again.",
  by_you: "On your never-contact list.",
};

/* ---------- reading ---------- */

function obj(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function num(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value))) return Number(value);
  return null;
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string" && v.trim() !== "") : [];
}

function stageOf(value: unknown): Stage {
  return STAGES.includes(value as Stage) ? (value as Stage) : "new";
}

/** A fit score as a whole number from 0 to 100, or null when the person hasn't been scored. */
export function toFit(value: unknown): number | null {
  const n = num(value);
  if (n === null) return null;
  return Math.max(0, Math.min(100, Math.round(n)));
}

/** "fit 92" or "not scored yet", for labels. */
export function fitLabel(fit: number | null): string {
  return fit === null ? "not scored yet" : `fit ${fit}`;
}

const EMAIL_STATUSES: readonly EmailStatus[] = ["verified", "found", "risky", "invalid", "missing"];

/** How to reach someone, from the API's `{email, email_status, linkedin}`, a nested `{email:
    {address, status}}`, or the candidate's own fields. The API always sends `email_status`; the
    fallback (found when there's an address) only covers older card data. */
export function toReach(raw: unknown, fallback: Record<string, unknown> = {}): Reach {
  const r = obj(raw);
  const emailField = r.email;
  let email: string | null = null;
  let status = "";
  if (typeof emailField === "string") email = emailField || null;
  else if (emailField && typeof emailField === "object") {
    const e = obj(emailField);
    email = str(e.address) || str(e.value) || null;
    status = str(e.status);
  }
  email ??= str(fallback.email) || null;
  status = status || str(r.email_status) || str(r.status);
  const emailStatus: EmailStatus = EMAIL_STATUSES.includes(status as EmailStatus)
    ? (status as EmailStatus)
    : email
      ? "found"
      : "missing";
  const linkedinField = r.linkedin;
  const linkedin =
    typeof linkedinField === "string" && linkedinField
      ? linkedinField
      : linkedinField === true
        ? str(fallback.linkedin) || "linkedin"
        : str(fallback.linkedin) || null;
  return { email, emailStatus: email ? emailStatus : "missing", linkedin };
}

export function toPersonRow(raw: unknown): PersonRow | null {
  const r = obj(raw);
  const profile = obj(r.profile);
  const id = str(r.id) || str(r.candidate_id);
  if (!id) return null;
  return {
    id,
    name: str(r.name) || "Unnamed candidate",
    title: str(r.title) || str(profile.title),
    company: str(r.company) || str(profile.company),
    years: num(r.years) ?? num(profile.years),
    location: str(r.location) || str(profile.location),
    fit: toFit(r.fit ?? r.score),
    proposed: r.proposed === true,
    reason: str(r.reason) || str(r.why),
    stage: stageOf(r.stage),
    reach: toReach(r.reach, r),
  };
}

/** The filter part of a people ref, `search:<id>:proposed:4` → "proposed". */
export function filterOf(ref: string): string {
  return ref.split(":")[2] ?? "";
}

export function toPeopleData(data: unknown, ref: string): PeopleData {
  const d = obj(data);
  const rows = (Array.isArray(d.rows) ? d.rows : Array.isArray(d.people) ? d.people : [])
    .map(toPersonRow)
    .filter((r): r is PersonRow => r !== null);
  const total = num(d.total);
  const filter = str(d.filter) || filterOf(ref) || "proposed";
  return {
    searchId: str(d.search_id) || ref.split(":")[1] || "",
    filter,
    title: str(d.title) || str(d.search_title),
    total: total !== null ? Math.max(total, rows.length) : rows.length,
    line: num(d.line),
    closed: str(d.search_status) === "closed",
    rows,
  };
}

function toVerdict(raw: unknown): Verdict | null {
  const v = obj(raw);
  const line = str(v.line);
  if (!line) return null;
  const result = v.result === "met" || v.result === "partial" || v.result === "missed" ? v.result : null;
  return { line, result, evidence: str(v.evidence), weight: num(v.weight) };
}

function toCareer(raw: unknown): CareerItem | null {
  const c = obj(raw);
  const title = str(c.title);
  const company = str(c.company);
  if (!title && !company) return null;
  const from = c.from ?? c.start;
  const to = c.to ?? c.end;
  return {
    from: typeof from === "number" ? String(from) : str(from),
    to: typeof to === "number" ? String(to) : str(to) || null,
    title,
    company,
    detail: str(c.detail),
  };
}

/** The person card's data, whether the candidate sits under `candidate` or beside the fit. */
export function toPersonData(data: unknown, ref: string): PersonData {
  const d = obj(data);
  const c = Object.keys(obj(d.candidate)).length ? { ...d, ...obj(d.candidate) } : d;
  const profile = obj(c.profile);
  const origin = obj(c.origin);
  const stage = stageOf(c.stage);
  const fit = toFit(c.fit ?? c.score);
  const line = num(c.line);
  const career = (Array.isArray(c.career) ? c.career : Array.isArray(profile.career) ? profile.career : [])
    .map(toCareer)
    .filter((x): x is CareerItem => x !== null);
  const next = obj(c.next_step);
  const kind = str(next.kind);
  const bool = (key: string) => c[key] === true;
  return {
    id: str(c.id) || str(c.candidate_id) || ref.split(":")[1] || "",
    personId: str(c.person_id),
    searchId: str(c.search_id),
    searchTitle: str(c.search_title),
    name: str(c.name) || "Unnamed candidate",
    title: str(c.title) || str(profile.title),
    company: str(c.company) || str(profile.company),
    location: str(c.location) || str(profile.location),
    years: num(c.years) ?? num(profile.years),
    summary: str(c.summary) || str(profile.summary),
    reason: str(c.reason) || str(c.why),
    skills: strings(c.skills).length ? strings(c.skills) : strings(profile.skills),
    fit,
    line,
    stage,
    proposed: typeof c.proposed === "boolean" ? c.proposed : stage === "new" && line !== null && fit !== null && fit >= line,
    can: {
      approve: typeof c.can_approve === "boolean" ? c.can_approve : canDecide(stage, "approve"),
      skip: typeof c.can_skip === "boolean" ? c.can_skip : canDecide(stage, "skip"),
      undo: typeof c.can_undo === "boolean" ? c.can_undo : canDecide(stage, "undo"),
      resolve: typeof c.can_resolve === "boolean" ? c.can_resolve : false,
      logReply: bool("can_log_reply"),
      pause: bool("can_pause"),
      resume: bool("can_resume"),
      sendNow: bool("can_send_now"),
      cancel: bool("can_cancel"),
      takeOver: bool("can_take_over"),
    },
    nextStepLine: str(c.next_step_line),
    nextStepKind: kind === "send" || kind === "wait_reply" || kind === "wait_you" || kind === "check_in" ? kind : "none",
    waitingMessageId: str(c.waiting_message_id) || null,
    paused: c.paused === true,
    doNotContact: str(c.do_not_contact) || null,
    handoffWhy: str(c.handoff_why),
    searchClosed: str(c.search_status) === "closed",
    verdicts: (Array.isArray(c.verdicts) ? c.verdicts : []).map(toVerdict).filter((v): v is Verdict => v !== null),
    career,
    reach: toReach(c.reach, c),
    origin: { kind: str(origin.kind) || "paste", fetchedAt: str(origin.fetched_at) || null },
  };
}

/* ---------- labels ---------- */

/** "Staff Engineer at Lumen Pay · 9 yrs · Toronto", under a name. */
export function roleLine(p: { title: string; company: string; years: number | null; location: string }): string {
  const role = p.title && p.company ? `${p.title} at ${p.company}` : p.title || p.company;
  const years = p.years !== null && p.years > 0 ? `${yearsLabel(p.years)}` : "";
  return [role, years, p.location].filter(Boolean).join(" · ");
}

export function yearsLabel(years: number): string {
  const n = Math.round(years);
  return `${n} yr${n === 1 ? "" : "s"}`;
}

/** The people card's title: "2 proposed people", "1 approved person". */
export function peopleTitle(filter: string, total: number): string {
  const noun = total === 1 ? "person" : "people";
  switch (filter) {
    case "proposed":
      return `${total} proposed ${noun}`;
    case "approved":
    case "skipped":
    case "contacted":
    case "replied":
    case "interested":
    case "declined":
      return `${total} ${filter} ${noun}`;
    case "new":
      return `${total} new ${noun}`;
    default:
      return total === 1 ? "1 person" : `${total} people`;
  }
}

/** What the people card says when it has no rows. */
/** The footer of a people card on a closed search, in place of Approve and Skip. */
export const PEOPLE_CLOSED = "This search is closed, so its people can't change.";

export function peopleEmpty(filter: string): string {
  if (filter === "proposed") return "No one is waiting for your approval. New people appear here after the next search run.";
  return "No one here yet.";
}

/** "Top 4 shown" when the card holds fewer rows than the total. */
export function shownLabel(shown: number, total: number): string {
  return shown > 0 && shown < total ? `top ${shown} shown` : "";
}

/** "1 selected", "+8 more · 2 selected" for the people card's footer. */
export function selectionNote(selected: number, shown: number, total: number): string {
  const more = total > shown ? `+${total - shown} more · ` : "";
  return `${more}${selected} selected`;
}

/** What happened after a decision ran on one or several people. */
export function actedNote(verb: "approve" | "skip" | "undo", count: number): string {
  const who = count === 1 ? "1 person" : `${count} people`;
  if (verb === "approve") return `Approved ${who}.`;
  if (verb === "skip") return `Skipped ${who}.`;
  return `Moved ${who} back to waiting.`;
}

export const EMAIL_LABELS: Record<EmailStatus, string> = {
  verified: "Verified work address",
  found: "Found, not verified yet",
  risky: "Found, may bounce",
  invalid: "Address doesn't accept mail",
  missing: "Not found yet",
};

export const RESULT_LABELS: Record<VerdictResult, string> = { met: "met", partial: "partial", missed: "missed" };

export function resultLabel(result: VerdictResult | null): string {
  return result ? RESULT_LABELS[result] : "not scored";
}

const ORIGIN_LABELS: Record<string, string> = {
  paste: "Pasted profile",
  pdf: "LinkedIn profile PDF",
  export: "LinkedIn CSV export",
  pdl: "People Data Labs",
  apollo: "Apollo",
};

export function originLabel(origin: Origin, now: Date = new Date()): string {
  const source = ORIGIN_LABELS[origin.kind] ?? "Added by you";
  if (!origin.fetchedAt) return source;
  const date = new Date(origin.fetchedAt);
  if (Number.isNaN(date.getTime())) return source;
  const opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" };
  if (date.getFullYear() !== now.getFullYear()) opts.year = "numeric";
  return `${source}, ${date.toLocaleDateString("en-US", opts)}`;
}

/** "2021 to now", "2016 to 2019", "2019" for a career line. */
export function careerRange(item: Pick<CareerItem, "from" | "to">): string {
  if (!item.from && !item.to) return "";
  if (!item.to) return item.from ? `${item.from} to now` : "";
  if (!item.from) return `Until ${item.to}`;
  return item.from === item.to ? item.from : `${item.from} to ${item.to}`;
}

/** The stage line on the person card, amber only while the person waits on the recruiter. */
/** The stage line on a person. A handed-off person waits on the recruiter (amber) until they
    mark it done; without `can` it's read as still waiting. */
export function stageNote(
  p: Pick<PersonData, "stage" | "proposed"> & { can?: Pick<PersonData["can"], "resolve">; handoffWhy?: string },
): { text: string; need: boolean } {
  // An open hand-off waits on the recruiter whatever stage the person is at.
  if (p.handoffWhy) return { text: "Handed to you", need: true };
  if (p.stage === "new") return p.proposed ? { text: "Waiting for your approval", need: true } : { text: "Below the fit line", need: false };
  if (p.stage === "handed_off") {
    const waiting = p.can ? p.can.resolve : true;
    return { text: waiting ? "Handed to you" : STAGE_LABELS.handed_off, need: waiting };
  }
  return { text: STAGE_LABELS[p.stage], need: false };
}

/** Counts of each verdict result, for the person card's evidence summary. */
export function verdictCounts(verdicts: readonly Verdict[]): Record<VerdictResult, number> {
  const counts: Record<VerdictResult, number> = { met: 0, partial: 0, missed: 0 };
  for (const v of verdicts) if (v.result) counts[v.result]++;
  return counts;
}

/** The fit score plan 4.3 describes, for checking the API's number in fixtures and tests:
    each verdict weighted by its rubric line (met 1, partial 0.5, missed 0), 0 to 100. */
export function fitScore(verdicts: readonly { line: string; result: VerdictResult }[], rubric: readonly { line: string; weight: number }[]): number {
  const total = rubric.reduce((sum, r) => sum + Math.max(0, r.weight), 0);
  if (total <= 0) return 0;
  const credit: Record<VerdictResult, number> = { met: 1, partial: 0.5, missed: 0 };
  let earned = 0;
  for (const r of rubric) {
    const v = verdicts.find((x) => x.line.trim().toLowerCase() === r.line.trim().toLowerCase());
    if (v) earned += Math.max(0, r.weight) * credit[v.result];
  }
  return Math.round((earned / total) * 100);
}

/** The person card's key for a candidate. */
export function personKey(candidateId: string): string {
  return `person:candidate:${candidateId}`;
}
