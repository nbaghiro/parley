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
    title: "Unknown type",
    note: "A card type this version can't show yet renders as a link.",
    card: card("people", "search:fixture-draft:proposed", {}),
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
  if (current.type === "notice") data.resolved = true;
  return { ...current, data };
}
