/* Card fixtures for the component tests: every card type in the states worth
   looking at. The plan's brief mirrors the drafting demo account (api/app/demo.py). */

import type { CardOut } from "@/lib/api/conversation";

import type { NeedsCardData } from "./needs";
import type { StatsCardData } from "./stats";

const AT = "2026-11-27T15:12:00Z";

export const PLAN_BRIEF = {
  role: {
    value: {
      title: "Senior Backend Engineer, Payments",
      company: "Northwind",
      location: "Toronto or remote in Canada",
      level: "Senior",
      salary: "$170k to $195k CAD",
    },
    by: "parley",
    at: AT,
  },
  objective: { value: "Hire one engineer to own the ledger and payouts services this quarter.", by: "parley", at: AT },
  criteria: {
    value: {
      must: ["Payments or ledger systems", "Go or Java", "6+ years backend"],
      nice: ["Postgres at scale", "Mentoring"],
      titles: ["Senior Backend Engineer", "Staff Engineer", "Backend Lead"],
      companies: [],
      locations: ["Toronto", "Remote, Canada"],
      exclude: ["Current Northwind employees"],
    },
    by: "parley",
    at: AT,
  },
  rubric: {
    value: [
      { line: "Payments or ledger experience", detail: "", weight: 35 },
      { line: "Go or Java in production", detail: "", weight: 25 },
      { line: "Seniority and scope", detail: "", weight: 25 },
      { line: "Location fit", detail: "", weight: 15 },
    ],
    by: "parley",
    at: AT,
  },
  line: { value: 80, by: "you", at: AT },
  guidance: { value: ["Never mention the salary range."], by: "you", at: AT },
  source: { value: { kind: "paste", text: "Senior Backend Engineer, Payments...", file: null }, by: null, at: null },
};

const JD = `Senior Backend Engineer, Payments
Northwind · Toronto or remote in Canada

You'll own the ledger and payouts services that move money for 2 million small businesses.
We work in Go and Postgres, deploy many times a day, and share on-call across the team.

What you'll do
- Design and run the double-entry ledger
- Build payout scheduling and reconciliation`;

/** A card in the API's shape: its own fields beside type, ref and key (api/app/cards). */
function card(type: string, ref: string, data: Record<string, unknown>): CardOut {
  const key = `${type}:${ref}`;
  return { type, ref, key, data: { type, ref, key, ...data } };
}

/* The needs and stats cards are typed from the generated OpenAPI schema, so a fixture that drifts
   from the API's shape fails tsc (and NeedsStatsCards.test.tsx checks them at run time too). */
type Generated<T> = Omit<T, "type" | "ref" | "key">;

function needsCard(ref: string, data: Generated<NeedsCardData>): CardOut {
  return card("needs", ref, data);
}

function statsCard(ref: string, data: Generated<StatsCardData>): CardOut {
  return card("stats", ref, data);
}

/** Twelve days ending on the day of `AT`, oldest first, as the stats card sends them. */
const TREND_DATES = Array.from({ length: 12 }, (_, i) => new Date(Date.UTC(2026, 10, 16 + i)).toISOString().slice(0, 10));

const PEOPLE_ROWS = [
  {
    id: "fixture-maya",
    name: "Maya Okafor",
    title: "Staff Engineer, Payments",
    company: "Lumen Pay",
    years: 9,
    location: "Toronto",
    fit: 92,
    reason: "Led the move from nightly batch to real-time settlement on a Go ledger.",
    stage: "new",
    reach: { email: null, email_status: "missing", linkedin: "https://www.linkedin.com/in/maya-okafor" },
  },
  {
    id: "fixture-daniel",
    name: "Daniel Reyes",
    title: "Senior Backend Engineer",
    company: "Brightledger",
    years: 7,
    location: "Remote",
    fit: 87,
    reason: "Seven years on payouts and reconciliation in Java; no Go yet.",
    stage: "new",
    reach: { email: "daniel@brightledger.example", email_status: "verified", linkedin: "https://www.linkedin.com/in/daniel-reyes" },
  },
  {
    id: "fixture-priya",
    name: "Priya Natarajan",
    title: "Backend Lead, Fintech",
    company: "Coastline",
    years: 8,
    location: "Vancouver",
    fit: 84,
    reason: "Leads a payments team of five; Vancouver, open to remote.",
    stage: "new",
    reach: { email: null, linkedin: "https://www.linkedin.com/in/priya-natarajan" },
  },
  {
    id: "fixture-kwame",
    name: "Kwame Mensah",
    title: "Staff Engineer",
    company: "Trellis Payments",
    years: 10,
    location: "Toronto",
    fit: 81,
    reason: "Card issuing and ledgers at Trellis; strongest on scope, lighter on Go.",
    stage: "new",
    reach: { email: null, linkedin: null },
  },
];

const MAYA = {
  id: "fixture-maya",
  search_id: "fixture-live",
  name: "Maya Okafor",
  email: null,
  linkedin: "https://www.linkedin.com/in/maya-okafor",
  profile: {
    title: "Staff Engineer, Payments",
    company: "Lumen Pay",
    location: "Toronto",
    years: 9,
    summary: "Staff engineer on Lumen Pay's ledger. Led the move from nightly batch to real-time settlement.",
    skills: ["Go", "Postgres", "Kafka", "Double-entry ledgers"],
    career: [
      { from: "2021", to: null, title: "Staff Engineer, Payments", company: "Lumen Pay", detail: "Real-time settlement on the treasury ledger." },
      { from: "2018", to: "2021", title: "Senior Software Engineer", company: "Lumen Pay", detail: "Payout reliability and idempotency keys." },
      { from: "2015", to: "2018", title: "Backend Developer", company: "Shopify", detail: "Order and inventory services in Ruby, later Go." },
    ],
  },
  origin: { kind: "pdl", fetched_at: AT, basis: "legitimate_interest" },
  verdicts: [
    { line: "Payments or ledger experience", result: "met", evidence: "Runs the ledger at Lumen Pay" },
    { line: "Go or Java in production", result: "met", evidence: "Go since 2017" },
    { line: "Seniority and scope", result: "met", evidence: "Staff engineer, leads settlement" },
    { line: "Location fit", result: "partial", evidence: "Toronto, prefers remote" },
  ],
  stage: "new",
  fit: 92,
  line: 80,
  proposed: true,
  can_approve: true,
  can_skip: true,
  can_undo: false,
  reason: "She has built the thing this role owns: a Go ledger that settles in real time, at a company of similar size.",
  reach: { email: null, email_status: "missing", linkedin: "https://www.linkedin.com/in/maya-okafor" },
};

const TOMAS = {
  ...MAYA,
  id: "fixture-tomas",
  name: "Tomás Alvarez",
  email: "tomas.alvarez@example.com",
  profile: { ...MAYA.profile, title: "Senior Software Engineer", company: "Harbour Bank", years: 6, career: [] },
  origin: { kind: "export", fetched_at: AT, basis: "legitimate_interest" },
  stage: "contacted",
  fit: 84,
  proposed: false,
  can_approve: false,
  can_skip: false,
  can_undo: false,
  reason: "",
  reach: { email: "tomas.alvarez@example.com", email_status: "verified", linkedin: null },
};

const DRAFT_INTRO = {
  message_id: "fixture-intro",
  search_id: "fixture-live",
  candidate: { id: "fixture-maya", name: "Maya Okafor", fit: 92, linkedin: "https://www.linkedin.com/in/maya-okafor-fixture" },
  channel: "email",
  step: "Intro",
  from: "sam.patel@example.com",
  to: "maya.okafor@lumenpay.example",
  subject: "Ledger work at Northwind",
  body: "Hi Maya,\n\nYour work moving Lumen Pay's ledger to real-time settlement is close to what Northwind's payments team starts next quarter.\n\nWould you be open to a 20-minute call next week?\n\nSam",
  status: "draft",
  due_at: null,
  sent_at: null,
};

const LIVE_BRIEF = { ...PLAN_BRIEF, role: { ...PLAN_BRIEF.role, value: { ...PLAN_BRIEF.role.value, title: "Data Engineer", salary: "" } } };

const REPLY_ANSWER = {
  message_id: "fixture-answer",
  subject: "Re: Senior backend role on payments at Northwind",
  body: "Hi Fatima, good question. The team runs a one-week rotation every six weeks with a secondary, and last quarter averaged about two pages a week. Would Tuesday at 2pm or Wednesday at 11am work for a call?",
  status: "draft",
  due_at: null,
  sent_at: null,
  from: "avery@northwind.example",
};

const REPLY_QUESTION = {
  message_id: "fixture-reply",
  search_id: "fixture-live",
  search_title: "Senior Backend Engineer, Payments",
  candidate: { id: "fixture-fatima", name: "Fatima Haddad", fit: 91, title: "Staff Engineer", company: "Lumen Pay", stage: "replied" },
  channel: "email",
  received_at: "2026-11-27T14:38:00Z",
  subject: "Re: Senior backend role on payments at Northwind",
  body: "I'm interested in hearing more. Before a call, can you tell me what on-call looks like for the team? I'm coming off a rough rotation.",
  intent: "question",
  summary: "Fatima is interested and asked about on-call before a call. Parley answered from the brief.",
  answer: REPLY_ANSWER,
  handoff: null,
  state: "open",
};

export const FIXTURES: { title: string; note: string; card: CardOut }[] = [
  {
    title: "Plan, draft",
    note: "A plan waiting to be started. Each section can be edited; Start search runs start.",
    card: card("plan", "search:fixture-draft", {
      search_id: "fixture-draft",
      title: "Senior Backend Engineer, Payments",
      status: "draft",
      brief: PLAN_BRIEF,
      missing: [],
      can_start: true,
    }),
  },
  {
    title: "Plan, running",
    note: "After Start: the footer shows the status instead of the button.",
    card: card("plan", "search:fixture-live", { search_id: "fixture-live", title: "Data Engineer", status: "running", brief: LIVE_BRIEF, missing: [], can_start: false }),
  },
  {
    title: "Plan, not ready",
    note: "A new draft before Parley has read a description. Start waits for what sourcing needs.",
    card: card("plan", "search:fixture-empty", {
      search_id: "fixture-empty",
      title: "New search",
      status: "draft",
      brief: {},
      missing: ["Add the job title.", "Add at least one rubric line."],
      can_start: false,
    }),
  },
  {
    title: "File",
    note: "An attached job description with its first lines. Open loads the rest.",
    card: card("file", "file:fixture-jd", {
      file_key: "fixture-jd",
      name: "Senior Backend Engineer, Payments.pdf",
      content_type: "application/pdf",
      size: 48213,
      pages: 2,
      lines: JD.split("\n").filter((l) => l.trim()).slice(0, 4),
      text: null,
    }),
  },
  {
    title: "Suggestion, rubric",
    note: "A change Parley suggests from what the recruiter skipped. Accept applies it; Dismiss leaves the plan as it is.",
    card: card("proposal", "decision:fixture-proposal", {
      decision_id: "fixture-proposal",
      search_id: "fixture-live",
      search_title: "Senior Backend Engineer, Payments",
      change: { rubric: [{ line: "Payments or ledger experience", detail: "", weight: 45 }, { line: "Go or Java in production", detail: "", weight: 25 }] },
      why: "You skipped 9 of the last 12 people without payments experience.",
      status: "open",
      accepted: null,
      created_at: AT,
      can_accept: true,
      can_dismiss: true,
    }),
  },

  {
    title: "Suggestion, answered",
    note: "After the recruiter accepted it.",
    card: card("proposal", "decision:fixture-proposal-done", {
      decision_id: "fixture-proposal-done",
      search_id: "fixture-live",
      search_title: "Senior Backend Engineer, Payments",
      change: { line: 75 },
      why: "No one has replied in 7 days. A lower fit line widens the pool.",
      status: "resolved",
      accepted: true,
      created_at: AT,
      can_accept: false,
      can_dismiss: false,
    }),
  },


  {
    title: "People, proposed",
    note: "People at or above the fit line, waiting for approval. Select some or all, then approve or skip them.",
    card: card("people", "search:fixture-live:proposed", {
      search_id: "fixture-live",
      filter: "proposed",
      limit: 4,
      line: 80,
      total: 6,
      rows: PEOPLE_ROWS,
    }),
  },
  {
    title: "People, none waiting",
    note: "Everyone proposed has been approved or skipped.",
    card: card("people", "search:fixture-empty:proposed", { search_id: "fixture-empty", filter: "proposed", total: 0, rows: [] }),
  },
  {
    title: "Person, proposed",
    note: "One candidate with the evidence for each rubric line. Approve and Skip change the stage.",
    card: card("person", "candidate:fixture-maya", MAYA),
  },
  {
    title: "Person, contacted",
    note: "After the intro went out: no approve or skip, only the details.",
    card: card("person", "candidate:fixture-tomas", TOMAS),
  },
  {
    title: "Connection, Gmail",
    note: "Gmail stopped accepting Parley's access. The fix leaves for Google's consent screen and comes back here.",
    card: card("connection", "connection:gmail", {
      provider: "gmail",
      name: "Gmail",
      handle: "avery@northwind.example",
      status: "failed",
      failure: "Google stopped accepting Parley's access.",
      checked_at: AT,
    }),
  },


  {
    title: "Draft, intro email",
    note: "An intro waiting for approval. Approve and send hands it to the worker; Edit changes the subject and message.",
    card: card("draft", "message:fixture-intro", DRAFT_INTRO),
  },
  {
    title: "Draft, approved",
    note: "Approved during quiet hours: it sends when they end, and can be cancelled until then.",
    card: card("draft", "message:fixture-approved", {
      ...DRAFT_INTRO,
      message_id: "fixture-approved",
      status: "approved",
      due_at: new Date(Date.now() + 14 * 3600_000).toISOString(),
    }),
  },
  {
    title: "Draft, held",
    note: "Approved, and held by a send check until it can go: here, quiet hours.",
    card: card("draft", "message:fixture-held", {
      ...DRAFT_INTRO,
      message_id: "fixture-held",
      status: "approved",
      held: "quiet_hours",
      due_at: new Date(Date.now() + 10 * 3600_000).toISOString(),
    }),
  },
  {
    title: "Draft, failed",
    note: "The worker couldn't send it. The reason shows in red, and it can be approved again once nothing stands in the way.",
    card: card("draft", "message:fixture-failed", {
      ...DRAFT_INTRO,
      message_id: "fixture-failed",
      status: "failed",
      problem: "Gmail didn't take it: Gmail answered 503.",
      can_approve: true,
      can_edit: true,
      can_discard: true,
    }),
  },
  {
    title: "Draft, Gmail not connected",
    note: "Nothing can send until Gmail is connected, so Approve waits.",
    card: card("draft", "message:fixture-nogmail", { ...DRAFT_INTRO, message_id: "fixture-nogmail", from: null }),
  },
  {
    title: "Draft, LinkedIn note",
    note: "Parley never sends on LinkedIn. Copy and open puts the note on the clipboard and opens the profile; I sent it records it.",
    card: card("draft", "message:fixture-linkedin", {
      message_id: "fixture-linkedin",
      search_id: "fixture-live",
      candidate: { id: "fixture-daniel", name: "Daniel Reyes", fit: 87, linkedin: "https://www.linkedin.com/in/daniel-reyes-fixture" },
      channel: "linkedin",
      step: "Note",
      from: null,
      subject: null,
      body: "Hi Daniel, I recruit for Northwind's payments team. Your reconciliation work at Brightledger is close to what they're building. Open to connecting?",
      status: "draft",
      due_at: null,
      sent_at: null,
    }),
  },
  {
    title: "Draft, sent",
    note: "After the worker sent it: the message as it went out, with no actions.",
    card: card("draft", "message:fixture-sent", {
      ...DRAFT_INTRO,
      message_id: "fixture-sent",
      status: "sent",
      sent_at: "2026-11-24T14:05:00Z",
    }),
  },
  {
    title: "Reply, with an answer drafted",
    note: "A question Parley can answer from the brief. Send answer approves the draft and the worker sends it on the same thread.",
    card: card("reply", "message:fixture-reply", REPLY_QUESTION),
  },
  {
    title: "Reply, handed to you",
    note: "The reply matched a hand-off rule, so Parley didn't draft an answer. Take over, or mark it not now.",
    card: card("reply", "message:fixture-handoff", {
      ...REPLY_QUESTION,
      message_id: "fixture-handoff",
      candidate: { id: "fixture-hannah", name: "Hannah Lee", fit: 84, title: "Senior Software Engineer", company: "Brightledger", stage: "replied" },
      body: "Thanks for reaching out. What's the salary range for this one?",
      intent: "question",
      summary: "Hannah asked about pay before agreeing to a call.",
      handoff: "asks about pay",
      answer: null,
    }),
  },
  {
    title: "Reply, answered",
    note: "After the answer went out: the reply and the answer as sent, with no actions.",
    card: card("reply", "message:fixture-answered", {
      ...REPLY_QUESTION,
      message_id: "fixture-answered",
      intent: "interested",
      state: "answered",
      answer: { ...REPLY_ANSWER, status: "sent", sent_at: "2026-11-27T16:40:00Z" },
    }),
  },
  {
    title: "Reply, opted out",
    note: "Someone asked not to be contacted: their address is blocked and there's nothing to answer.",
    card: card("reply", "message:fixture-optout", {
      ...REPLY_QUESTION,
      message_id: "fixture-optout",
      body: "Please remove me from your list.",
      intent: "opt_out",
      summary: "Fatima asked not to be contacted again.",
      answer: null,
      state: "closed",
    }),
  },
  {
    title: "Needs you, waiting",
    note: "The morning brief's count of what's waiting, one line each. Start review and Open go to Needs you.",
    card: needsCard("user:fixture-user", {
      search_id: null,
      search_title: null,
      total: 21,
      groups: [
        { key: "handoffs", label: "Handed to you", count: 1, line: "Tomás Alvarez", first: "person:candidate:fixture-tomas" },
        { key: "replies", label: "Replies", count: 1, line: "Fatima Haddad: asked about on-call", first: "reply:message:fixture-reply" },
        { key: "drafts", label: "Messages to approve", count: 3, line: "For Priya, Marcus and Elena", first: "draft:message:fixture-draft" },
        { key: "people", label: "People to review", count: 12, line: "In Senior Backend Engineer, Payments and Engineering Manager, Fraud", first: "person:candidate:fixture-daniel" },
        { key: "proposals", label: "Suggestions", count: 3, line: "Raise the weight on payments experience", first: "proposal:decision:fixture-proposal" },
        { key: "connections", label: "Connections", count: 1, line: "Gmail needs reconnecting", first: "connection:connection:gmail" },
      ],
    }),
  },
  {
    title: "Needs you, nothing waiting",
    note: "Nothing waits on the recruiter: no amber, and no review to start.",
    card: needsCard("user:fixture-quiet", {
      search_id: null,
      search_title: null,
      total: 0,
      groups: [
        { key: "handoffs", label: "Handed to you", count: 0, line: "", first: null },
        { key: "replies", label: "Replies", count: 0, line: "", first: null },
        { key: "drafts", label: "Messages to approve", count: 0, line: "", first: null },
        { key: "people", label: "People to review", count: 0, line: "", first: null },
        { key: "proposals", label: "Suggestions", count: 0, line: "", first: null },
        { key: "connections", label: "Connections", count: 0, line: "", first: null },
      ],
    }),
  },
  {
    title: "Stats, one search",
    note: "A search's funnel, its reply rate and replies per day over the last 12 days.",
    card: statsCard("search:fixture-live", {
      scope: "search",
      search_id: "fixture-live",
      title: "Senior Backend Engineer, Payments",
      status: "running",
      since: "2026-11-03T14:00:00Z",
      funnel: { sourced: 214, qualified: 61, contacted: 41, replied: 12, interested: 5, handed_off: 2 },
      reply_rate: 29,
      days: TREND_DATES,
      trend: [0, 1, 0, 2, 1, 1, 3, 0, 2, 1, 0, 1],
      sent_trend: [3, 4, 2, 5, 3, 4, 6, 2, 4, 3, 2, 3],
      today: { sent: 3, replies: 1, added: 6 },
      searches: [],
    }),
  },
  {
    title: "Stats, every search",
    note: "The recruiter's pipeline across searches, with a row per search that opens it.",
    card: statsCard("user:fixture-user", {
      scope: "user",
      search_id: null,
      title: "All searches",
      status: null,
      since: "2026-10-20T14:00:00Z",
      funnel: { sourced: 402, qualified: 98, contacted: 66, replied: 17, interested: 7, handed_off: 3 },
      reply_rate: 26,
      days: TREND_DATES,
      trend: [1, 2, 0, 3, 1, 2, 4, 1, 2, 2, 0, 1],
      sent_trend: [5, 6, 4, 7, 5, 6, 8, 4, 6, 5, 3, 4],
      today: { sent: 4, replies: 1, added: 9 },
      searches: [
        {
          search_id: "fixture-live",
          title: "Senior Backend Engineer, Payments",
          status: "running",
          funnel: { sourced: 214, qualified: 61, contacted: 41, replied: 12, interested: 5, handed_off: 2 },
          reply_rate: 29,
          trend: [0, 1, 0, 2, 1, 1, 3, 0, 2, 1, 0, 1],
        },
        {
          search_id: "fixture-paused",
          title: "Product Designer",
          status: "paused",
          funnel: { sourced: 188, qualified: 37, contacted: 25, replied: 5, interested: 2, handed_off: 1 },
          reply_rate: 20,
          trend: [1, 1, 0, 1, 0, 1, 1, 1, 0, 1, 0, 0],
        },
      ],
    }),
  },
  {
    title: "Stats, nothing yet",
    note: "A search before anyone is sourced.",
    card: statsCard("search:fixture-draft", {
      scope: "search",
      search_id: "fixture-draft",
      title: "Data Engineer",
      status: "draft",
      since: null,
      funnel: { sourced: 0, qualified: 0, contacted: 0, replied: 0, interested: 0, handed_off: 0 },
      reply_rate: null,
      days: TREND_DATES,
      trend: Array<number>(12).fill(0),
      sent_trend: Array<number>(12).fill(0),
      today: { sent: 0, replies: 0, added: 0 },
      searches: [],
    }),
  },
  {
    title: "Unknown type",
    note: "A card type this version can't show yet renders as a link.",
    card: card("timeline", "search:fixture-draft", {}),
  },
];

/** What the fixture actions do to a card: enough to see each state. */
export function fakeAct(current: CardOut, verb: string, args: Record<string, unknown>): CardOut {
  const data = { ...(current.data as Record<string, unknown>) };
  if (current.type === "plan" && verb === "start") {
    data.status = "running";
    data.can_start = false;
  }
  if (current.type === "plan" && verb === "edit_section") {
    const brief = { ...(data.brief as Record<string, unknown>) };
    const section = String(args.section);
    brief[section] = { value: args.value, by: "you", at: new Date().toISOString() };
    data.brief = brief;
  }
  if (current.type === "plan" && verb === "set_rules") {
    const rules = { ...(data.rules as Record<string, unknown> | undefined), ...args };
    data.rules = rules;
    data.effective = { ...(data.effective as Record<string, unknown> | undefined), ...Object.fromEntries(Object.entries(args).filter(([, v]) => v !== null)) };
  }
  if (current.type === "file" && verb === "open") data.text = JD;
  if (current.type === "people" && (verb === "approve" || verb === "skip")) {
    const ids = new Set(Array.isArray(args.candidate_ids) ? (args.candidate_ids as string[]) : []);
    const rows = (data.rows as { id: string }[]).filter((r) => !ids.has(r.id));
    data.total = Math.max(0, Number(data.total) - ((data.rows as unknown[]).length - rows.length));
    data.rows = rows;
  }
  if (current.type === "people" && verb === "undo") {
    const ids = new Set(Array.isArray(args.candidate_ids) ? (args.candidate_ids as string[]) : []);
    const rows = data.rows as { id: string }[];
    const back = PEOPLE_ROWS.filter((r) => ids.has(r.id) && !rows.some((row) => row.id === r.id));
    data.rows = PEOPLE_ROWS.filter((r) => back.includes(r) || rows.some((row) => row.id === r.id));
    data.total = Number(data.total) + back.length;
  }
  if (current.type === "person" && (verb === "approve" || verb === "skip" || verb === "undo")) {
    const stage = verb === "approve" ? "approved" : verb === "skip" ? "skipped" : "new";
    data.stage = stage;
    data.proposed = stage === "new" && Number(data.fit) >= Number(data.line);
    data.can_approve = stage !== "approved";
    data.can_skip = stage !== "skipped";
    data.can_undo = stage !== "new";
  }
  if (current.type === "proposal") {
    data.status = "resolved";
    data.accepted = verb === "accept";
    data.can_accept = false;
    data.can_dismiss = false;
  }
  if (current.type === "draft") {
    if (verb === "approve") {
      data.status = "approved";
      data.problem = "";
      data.due_at = new Date(Date.now() + 5 * 60_000).toISOString();
    }
    if (verb === "edit") Object.assign(data, args);
    if (verb === "discard") data.status = "cancelled";
    if (verb === "cancel") {
      data.status = "draft";
      data.can_cancel = false;
    }
    if (verb === "copy_open") data.opened_at = new Date().toISOString();
    if (verb === "mark_sent") {
      data.status = "sent";
      data.sent_at = new Date().toISOString();
    }
  }
  if (current.type === "reply") {
    const answer = data.answer ? { ...(data.answer as Record<string, unknown>) } : null;
    if (verb === "send_answer" && answer) {
      answer.status = "approved";
      answer.due_at = new Date(Date.now() + 5 * 60_000).toISOString();
      data.state = "answered";
    }
    if (verb === "edit_answer" && answer) Object.assign(answer, args);
    if (verb === "take_over") data.state = "taken_over";
    if (verb === "not_now") data.state = "not_now";
    data.answer = answer;
  }
  return { ...current, data };
}

/** The person card for a row of the people fixture. */
export function fixturePerson(id: string): CardOut {
  const row = PEOPLE_ROWS.find((r) => r.id === id) ?? PEOPLE_ROWS[0]!;
  return card("person", `candidate:${row.id}`, {
    ...MAYA,
    id: row.id,
    name: row.name,
    fit: row.fit,
    reason: row.reason,
    profile: { ...MAYA.profile, title: row.title, company: row.company, location: row.location, years: row.years },
    reach: row.reach,
  });
}
