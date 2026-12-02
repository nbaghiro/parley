/* The plan card's logic: reading the card's data, who last set each part, and the checks each
   editor runs before the change goes to the API (which validates the same shapes again in
   api/app/shapes.py). The plan has two halves: the brief, what the role is (`edit_section`), and
   the search's rules, how Parley runs it (`set_rules`). A rule the search doesn't set uses the
   recruiter's default from Ground rules. */

import type { Author, Brief, BriefSectionKey, SearchRules, SearchStatus } from "@/lib/api/conversation";
import { defaultRules, sequenceProblem, type Rules, type Step } from "@/lib/rules";

export type Role = Brief["role"]["value"];
export type Criteria = Brief["criteria"]["value"];
export type RubricLine = Brief["rubric"]["value"][number];
export type { Step };

/** The rules a search can set for itself. */
export type RuleKey = "autonomy" | "target" | "sequence" | "answers" | "handoff";
export type PlanPart = BriefSectionKey | RuleKey;

export type PlanData = {
  id: string;
  title: string;
  status: SearchStatus;
  brief: Brief;
  /** The search's own overrides; null means the recruiter's default. */
  rules: Partial<Record<RuleKey, unknown>>;
  /** The rules Parley works with: the defaults with this search's overrides on top. */
  effective: Rules;
  /** What has to be filled in before Start works, written for the recruiter (the API's check). */
  missing: string[];
  canStart: boolean;
};

export const SECTIONS: readonly BriefSectionKey[] = ["role", "objective", "criteria", "rubric", "line", "guidance"];
export const RULE_KEYS: readonly RuleKey[] = ["autonomy", "target", "sequence", "answers", "handoff"];

export function isRuleKey(part: PlanPart): part is RuleKey {
  return (RULE_KEYS as readonly string[]).includes(part);
}

export const SECTION_TITLES: Record<PlanPart, string> = {
  role: "Role",
  objective: "Objective",
  criteria: "Who to look for",
  rubric: "How I'll score",
  line: "Fit line",
  guidance: "Guidance",
  autonomy: "Autonomy",
  target: "In outreach",
  sequence: "Sequence",
  answers: "Answers alone",
  handoff: "Hand off when",
};

export const STATUS_LABELS: Record<SearchStatus, string> = {
  draft: "Draft",
  running: "Running",
  paused: "Paused",
  closed: "Closed",
};

const EMPTY_ROLE: Role = { title: "", company: "", location: "", level: "", salary: "" };
const EMPTY_CRITERIA: Criteria = { must: [], nice: [], titles: [], companies: [], locations: [], exclude: [] };

function obj(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

function section<T>(raw: unknown, fallback: T): { value: T; by: Author | null; at: string | null } {
  const s = obj(raw);
  const by = s.by === "you" || s.by === "parley" ? s.by : null;
  return { value: (s.value ?? fallback) as T, by, at: typeof s.at === "string" ? s.at : null };
}

/** The brief with every section present, so the card never reads a missing one. */
export function toBrief(raw: unknown): Brief {
  const b = obj(raw);
  const role = section<Role>(b.role, EMPTY_ROLE);
  const criteria = section<Criteria>(b.criteria, EMPTY_CRITERIA);
  return {
    role: { ...role, value: { ...EMPTY_ROLE, ...obj(role.value) } as Role },
    objective: section<string>(b.objective, ""),
    criteria: { ...criteria, value: { ...EMPTY_CRITERIA, ...obj(criteria.value) } as Criteria },
    rubric: section<RubricLine[]>(b.rubric, []),
    line: section<number>(b.line, 80),
    guidance: section<string[]>(b.guidance, []),
    source: section(b.source, { kind: "paste", text: "", file: null }) as Brief["source"],
  };
}

/** The plan card's data, whether the brief sits under `brief` or its sections beside the title. */
export function toPlanData(data: unknown, ref: string): PlanData {
  const d = obj(data);
  const status = d.status === "running" || d.status === "paused" || d.status === "closed" ? d.status : "draft";
  const id = typeof d.id === "string" ? d.id : typeof d.search_id === "string" ? d.search_id : ref.split(":")[1] ?? "";
  const missing = Array.isArray(d.missing) ? d.missing.filter((m): m is string => typeof m === "string") : [];
  const canStart = typeof d.can_start === "boolean" ? d.can_start : missing.length === 0 && (status === "draft" || status === "paused");
  return {
    id,
    title: typeof d.title === "string" && d.title ? d.title : "New search",
    status,
    brief: toBrief(d.brief ?? d.sections ?? d),
    rules: obj(d.rules),
    effective: { ...defaultRules(), ...obj(d.effective) } as Rules,
    missing,
    canStart,
  };
}

/** A rule's value as Parley uses it on this search. */
export function ruleValue(plan: PlanData, key: RuleKey): Rules[RuleKey] {
  return plan.effective[key];
}

/** Whether the search sets this rule itself, rather than using the recruiter's default. */
export function overrides(plan: PlanData, key: RuleKey): boolean {
  const value = plan.rules[key];
  return value !== null && value !== undefined;
}

/** Who set a part last, for the label under its title. */
export function partOwner(plan: PlanData, part: PlanPart): { label: string; mine: boolean } {
  if (isRuleKey(part)) return overrides(plan, part) ? { label: "This search", mine: true } : { label: "Your default", mine: true };
  const s = plan.brief[part];
  return { label: ownerLabel(s.by ?? null, s.at ?? null), mine: s.by === "you" };
}

export type { SearchRules };

/** "Northwind · Toronto or remote in Canada · Draft", under the plan's title. */
export function planSubtitle(plan: PlanData): string {
  const { company, location } = plan.brief.role.value;
  return [company, location, STATUS_LABELS[plan.status]].filter(Boolean).join(" · ");
}

/** Who set a section last: "You" or "Parley", with the date when known. */
export function ownerLabel(by: Author | null, at: string | null, now: Date = new Date()): string {
  if (!by) return "";
  const who = by === "you" ? "You" : "Parley";
  if (!at) return who;
  const date = new Date(at);
  if (Number.isNaN(date.getTime())) return who;
  const opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" };
  if (date.getFullYear() !== now.getFullYear()) opts.year = "numeric";
  return `${who}, ${date.toLocaleDateString("en-US", opts)}`;
}

/** Lines typed one per line into a list editor: trimmed, blanks dropped, repeats removed. */
export function linesToList(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of text.split("\n")) {
    const item = raw.trim().replace(/^[-*•]\s*/, "");
    const key = item.toLowerCase();
    if (!item || seen.has(key)) continue;
    seen.add(key);
    out.push(item);
  }
  return out;
}

export function listToLines(list: readonly string[]): string {
  return list.join("\n");
}

export function rubricTotal(lines: readonly { weight: number }[]): number {
  return lines.reduce((sum, l) => sum + (Number.isFinite(l.weight) ? l.weight : 0), 0);
}

/** Bar widths for the rubric, relative to the heaviest line so the shape reads at a glance. */
export function weightWidth(weight: number, lines: readonly { weight: number }[]): number {
  const max = Math.max(0, ...lines.map((l) => l.weight));
  return max > 0 ? Math.round((Math.max(0, weight) / max) * 100) : 0;
}

function isWhole(n: number, min: number, max: number): boolean {
  return Number.isInteger(n) && n >= min && n <= max;
}

/** What's wrong with an edited part, or null when it can be saved. */
export function sectionProblem(key: PlanPart, value: unknown): string | null {
  switch (key) {
    case "role": {
      const role = value as Role;
      if (!role.title.trim()) return "Give the role a title.";
      return null;
    }
    case "objective": {
      const text = String(value ?? "");
      if (!text.trim()) return "Write the objective in a sentence or two.";
      if (text.length > 2000) return "Keep the objective under 2,000 characters.";
      return null;
    }
    case "criteria": {
      const c = value as Criteria;
      if (c.must.length === 0 && c.nice.length === 0 && c.titles.length === 0) {
        return "Add at least one must-have, nice-to-have or title.";
      }
      return null;
    }
    case "rubric": {
      const lines = value as RubricLine[];
      if (lines.length === 0) return "Add at least one line to score against.";
      if (lines.some((l) => !l.line.trim())) return "Every rubric line needs a name.";
      if (lines.some((l) => !isWhole(l.weight, 0, 100))) return "Weights are whole numbers from 0 to 100.";
      if (rubricTotal(lines) === 0) return "At least one line needs a weight above 0.";
      return null;
    }
    case "line": {
      const n = Number(value);
      if (!isWhole(n, 0, 100)) return "The fit line is a whole number from 0 to 100.";
      return null;
    }
    case "guidance": {
      const items = value as string[];
      if (items.some((g) => g.length > 500)) return "Keep each instruction under 500 characters.";
      return null;
    }
    case "sequence":
      return sequenceProblem(value as Step[]);
    case "target": {
      const n = Number(value);
      if (!isWhole(n, 1, 200)) return "Use a whole number from 1 to 200.";
      return null;
    }
    case "autonomy":
    case "answers":
    case "handoff":
      return null;
  }
}

/** The value sent to the API: trimmed, steps in day order. */
export function cleanSection(key: PlanPart, value: unknown): unknown {
  switch (key) {
    case "role": {
      const role = value as Role;
      return Object.fromEntries(Object.entries(role).map(([k, v]) => [k, typeof v === "string" ? v.trim() : v]));
    }
    case "objective":
      return String(value ?? "").trim();
    case "rubric":
      return (value as RubricLine[]).map((l) => ({ ...l, line: l.line.trim(), detail: (l.detail ?? "").trim() }));
    case "line":
    case "target":
      return Number(value);
    case "sequence":
      return [...(value as Step[])].map((s) => ({ ...s, label: (s.label ?? "").trim() })).sort((a, b) => a.day - b.day);
    default:
      return value;
  }
}
