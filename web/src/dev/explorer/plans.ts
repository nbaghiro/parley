/* Plans for the New search examples, built on the draft plan fixture so the real plan card renders
   them. A description that matches no example gets the fixture's plan under its own title. */

import { FIXTURES, PLAN_BRIEF } from "@/cards/fixtures";
import type { CardOut } from "@/lib/api/conversation";

type Draft = {
  title: string;
  company: string;
  location: string;
  level: string;
  salary: string;
  objective: string;
  must: string[];
  nice: string[];
  titles: string[];
  locations: string[];
  rubric: [string, number][];
};

const DRAFTS: Record<string, Draft> = {
  "A senior backend engineer in Toronto": {
    title: "Senior Backend Engineer",
    company: "Northwind",
    location: "Toronto",
    level: "Senior",
    salary: "",
    objective: "Hire one senior engineer for the core platform team this quarter.",
    must: ["5+ years backend", "Distributed systems", "Go, Java or Python"],
    nice: ["Payments", "Mentoring"],
    titles: ["Senior Backend Engineer", "Senior Software Engineer"],
    locations: ["Toronto"],
    rubric: [
      ["Backend depth", 35],
      ["Systems at scale", 30],
      ["Seniority and scope", 20],
      ["Location fit", 15],
    ],
  },
  "An ICU nurse for nights in Calgary": {
    title: "Registered Nurse, ICU",
    company: "Foothills Health",
    location: "Calgary",
    level: "Registered nurse",
    salary: "",
    objective: "Fill two night-shift ICU positions before the winter surge.",
    must: ["Active RN licence in Alberta", "Critical care, 3+ years", "ACLS"],
    nice: ["CCRN", "Night shift experience"],
    titles: ["ICU Nurse", "Critical Care RN", "ICU Charge Nurse"],
    locations: ["Calgary", "Edmonton, open to moving"],
    rubric: [
      ["Critical care experience", 40],
      ["Certifications", 25],
      ["Night shifts", 20],
      ["Location fit", 15],
    ],
  },
  "An enterprise account executive, remote": {
    title: "Enterprise Account Executive",
    company: "Northwind",
    location: "Remote, Canada or US",
    level: "Senior",
    salary: "",
    objective: "Hire one account executive to open enterprise accounts in North America.",
    must: ["Closed six-figure deals", "B2B SaaS, 4+ years", "Full-cycle sales"],
    nice: ["Fintech buyers", "Expansion revenue"],
    titles: ["Enterprise Account Executive", "Senior Account Executive"],
    locations: ["Remote, Canada", "Remote, US"],
    rubric: [
      ["Enterprise deal size", 35],
      ["Quota attainment", 30],
      ["SaaS experience", 20],
      ["Industry fit", 15],
    ],
  },
  "A licensed electrician in Ottawa": {
    title: "Licensed Electrician",
    company: "Brightline Electric",
    location: "Ottawa",
    level: "Journeyperson",
    salary: "",
    objective: "Hire two journeyperson electricians for commercial projects starting in January.",
    must: ["309A licence", "Commercial work, 3+ years", "Valid driver's licence"],
    nice: ["Fire alarm systems", "Foreman experience"],
    titles: ["Electrician", "Journeyperson Electrician", "Commercial Electrician"],
    locations: ["Ottawa", "Gatineau"],
    rubric: [
      ["Licence and safety", 35],
      ["Commercial experience", 30],
      ["Specialties", 20],
      ["Location fit", 15],
    ],
  },
};

export function planFor(description: string): CardOut {
  const base = FIXTURES.find((f) => f.title === "Plan, draft")!.card;
  const draft = DRAFTS[description];
  const data = base.data as Record<string, unknown>;
  if (!draft) return { ...base, data: { ...data, title: description.slice(0, 60) } };
  const brief = {
    ...PLAN_BRIEF,
    role: {
      ...PLAN_BRIEF.role,
      value: {
        title: draft.title,
        company: draft.company,
        location: draft.location,
        level: draft.level,
        salary: draft.salary,
      },
    },
    objective: { ...PLAN_BRIEF.objective, value: draft.objective },
    criteria: {
      ...PLAN_BRIEF.criteria,
      value: {
        must: draft.must,
        nice: draft.nice,
        titles: draft.titles,
        companies: [],
        locations: draft.locations,
        exclude: [],
      },
    },
    rubric: { ...PLAN_BRIEF.rubric, value: draft.rubric.map(([line, weight]) => ({ line, detail: "", weight })) },
    handoff: { ...PLAN_BRIEF.handoff, value: [] },
    source: { value: { kind: "paste", text: description, file: null }, by: null, at: null },
  };
  return {
    ...base,
    ref: `search:${draft.title}`,
    key: `plan:search:${draft.title}`,
    data: { ...data, title: draft.title, brief },
  };
}

/** The one-search stats fixture with another search's title and numbers. */
export function statsFor(title: string, funnel: Record<string, number>, replyRate: number, trend: number[]): CardOut {
  const base = FIXTURES.find((f) => f.title === "Stats, one search")!.card;
  const data = base.data as Record<string, unknown>;
  return { ...base, data: { ...data, title, status: "paused", funnel, reply_rate: replyRate, trend } };
}
