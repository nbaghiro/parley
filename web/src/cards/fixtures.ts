/* Card fixtures for /dev/cards and the component tests: every card type in the states worth
   looking at. The plan's brief mirrors the drafting demo account (api/app/demo.py). */

import type { CardOut } from "@/lib/api/conversation";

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
    by: "planner",
    at: AT,
  },
  objective: { value: "Hire one engineer to own the ledger and payouts services this quarter.", by: "planner", at: AT },
  criteria: {
    value: {
      must: ["Payments or ledger systems", "Go or Java", "6+ years backend"],
      nice: ["Postgres at scale", "Mentoring"],
      titles: ["Senior Backend Engineer", "Staff Engineer", "Backend Lead"],
      companies: [],
      locations: ["Toronto", "Remote, Canada"],
      exclude: ["Current Northwind employees"],
    },
    by: "planner",
    at: AT,
  },
  rubric: {
    value: [
      { line: "Payments or ledger experience", detail: "", weight: 35 },
      { line: "Go or Java in production", detail: "", weight: 25 },
      { line: "Seniority and scope", detail: "", weight: 25 },
      { line: "Location fit", detail: "", weight: 15 },
    ],
    by: "planner",
    at: AT,
  },
  line: { value: 80, by: "user", at: AT },
  sequence: {
    value: [
      { day: 0, channel: "email", label: "Intro" },
      { day: 4, channel: "email", label: "Follow-up" },
      { day: 7, channel: "linkedin", label: "Note" },
    ],
    by: "planner",
    at: AT,
  },
  handoff: { value: ["asks about pay"], by: "user", at: AT },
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

const LIVE_BRIEF = { ...PLAN_BRIEF, role: { ...PLAN_BRIEF.role, value: { ...PLAN_BRIEF.role.value, title: "Data Engineer", salary: "" } } };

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
    title: "Plan, live",
    note: "After Start: the footer shows the status instead of the button.",
    card: card("plan", "search:fixture-live", { search_id: "fixture-live", title: "Data Engineer", status: "live", brief: LIVE_BRIEF, missing: [], can_start: false }),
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
    title: "Notice, needs you",
    note: "An error or limit with its fix. Amber while it waits on the recruiter.",
    card: card("notice", "log:fixture-retry", {
      notice_id: "fixture-retry",
      level: "warning",
      text: "Parley couldn't finish reading the description because the model didn't answer in time.",
      fix: { verb: "retry", label: "Try again" },
      resolved: false,
      search_id: null,
      message_id: null,
    }),
  },
  {
    title: "Notice, error",
    note: "A failure Parley can't fix on its own.",
    card: card("notice", "log:fixture-error", {
      notice_id: "fixture-error",
      level: "error",
      text: "The PDF has no text layer, so nothing could be read from it. Paste the description instead.",
      fix: null,
      resolved: false,
    }),
  },
  {
    title: "Notice, resolved",
    note: "After the fix ran or the notice was dismissed.",
    card: card("notice", "log:fixture-done", { notice_id: "fixture-done", level: "warning", text: "Today's agent limit for this search was reached.", fix: null, resolved: true }),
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
    title: "Unknown type",
    note: "A card type this version can't show yet renders as a link.",
    card: card("draft", "search:fixture-draft", {}),
  },
];

/** What the fixture actions do to a card: enough to see each state. */
export function fakeAct(current: CardOut, verb: string, args: Record<string, unknown>): CardOut {
  const data = { ...(current.data as Record<string, unknown>) };
  if (current.type === "plan" && verb === "start") {
    data.status = "live";
    data.can_start = false;
  }
  if (current.type === "plan" && verb === "edit_section") {
    const brief = { ...(data.brief as Record<string, unknown>) };
    const section = String(args.section);
    brief[section] = { value: args.value, by: "user", at: new Date().toISOString() };
    data.brief = brief;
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
  if (current.type === "notice") data.resolved = true;
  return { ...current, data };
}

/** The person card for a row of the people fixture, for the gallery's candidate sheet. */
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
