/* The plan card's logic: who last set each part, and the checks each editor runs before the
   change goes to the API (which validates the same shapes again in api/app/shapes.py). The plan
   has two halves: the brief, what the role is (`edit_section`), and the search's rules, how
   Parley runs it (`set_rules`). A rule the search doesn't set uses the recruiter's default from
   Ground rules. */

import type { Author, Brief, BriefSectionKey, CardOf } from "@/lib/api/conversation";
import type { SearchStatus } from "@/lib/api/endpoints";
import { sequenceProblem, type AnswerIntent, type Autonomy, type Step } from "@/lib/rules";

type Plan = CardOf<"plan">;
export type Role = Brief["role"]["value"];
export type Criteria = Brief["criteria"]["value"];
type RubricLine = Brief["rubric"]["value"][number];

/** What each part of the plan holds while it's edited. */
interface PartValues {
    role: Role;
    objective: string;
    criteria: Criteria;
    rubric: RubricLine[];
    line: number;
    guidance: string[];
    autonomy: Autonomy;
    target: number;
    sequence: Step[];
    answers: AnswerIntent[];
    handoff: string[];
    credits: number;
}

export type PlanPart = keyof PartValues;
/** The rules a search can set for itself. */
type RuleKey = Exclude<PlanPart, BriefSectionKey>;
/** One part with its value, as an editor holds it. */
export type PartDraft = { [K in PlanPart]: { key: K; value: PartValues[K] } }[PlanPart];

export const SECTIONS: readonly BriefSectionKey[] = [
    "role",
    "objective",
    "criteria",
    "rubric",
    "line",
    "guidance",
];
export const RULE_KEYS: readonly RuleKey[] = [
    "autonomy",
    "target",
    "sequence",
    "answers",
    "handoff",
    "credits",
];

function isRuleKey(part: PlanPart): part is RuleKey {
    return RULE_KEYS.some((key) => key === part);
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
    credits: "Credits",
};

export const STATUS_LABELS: Record<SearchStatus, string> = {
    draft: "Draft",
    running: "Running",
    paused: "Paused",
    closed: "Closed",
};

/** A part's current value, copied so an editor can change it freely. */
export function draftOf(key: PlanPart, plan: Pick<Plan, "brief" | "effective">): PartDraft {
    const { brief, effective } = plan;
    switch (key) {
        case "role":
            return { key, value: structuredClone(brief.role.value) };
        case "objective":
            return { key, value: brief.objective.value };
        case "criteria":
            return { key, value: structuredClone(brief.criteria.value) };
        case "rubric":
            return { key, value: structuredClone(brief.rubric.value) };
        case "line":
            return { key, value: brief.line.value };
        case "guidance":
            return { key, value: [...brief.guidance.value] };
        case "autonomy":
            return { key, value: effective.autonomy };
        case "target":
            return { key, value: effective.target };
        case "sequence":
            return { key, value: structuredClone(effective.sequence) };
        case "answers":
            return { key, value: [...effective.answers] };
        case "handoff":
            return { key, value: [...effective.handoff] };
        case "credits":
            return { key, value: effective.credits };
    }
}

/** What an editor opened from, sent with its save so the API refuses it (409 `changed`) when
    another tab has changed the part since: a brief section's stamp, or the rule as shown. */
export function seenArgs(
    key: PlanPart,
    plan: Pick<Plan, "brief" | "effective">,
): Record<string, unknown> {
    if (isRuleKey(key)) return { was: { [key]: plan.effective[key] } };
    return { at: plan.brief[key].at };
}

/** Whether the search sets this rule itself, rather than using the recruiter's default. */
export function overrides(plan: Pick<Plan, "rules">, key: RuleKey): boolean {
    return plan.rules[key] !== null;
}

/** Who set a part last, for the label under its title. */
export function partOwner(
    plan: Pick<Plan, "brief" | "rules">,
    part: PlanPart,
): { label: string; mine: boolean } {
    if (isRuleKey(part))
        return { label: overrides(plan, part) ? "This search" : "Your default", mine: true };
    const s = plan.brief[part];
    return { label: ownerLabel(s.by, s.at), mine: s.by === "you" };
}

/** "Northwind · Toronto or remote in Canada · Draft", under the plan's title. */
export function planSubtitle(plan: Pick<Plan, "brief" | "status">): string {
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

export function rubricTotal(lines: readonly { weight: number }[]): number {
    return lines.reduce((sum, l) => sum + (Number.isFinite(l.weight) ? l.weight : 0), 0);
}

/** Each line's share of the total weight, in whole percent that add up to 100 (largest
    remainder), since scoring divides by the total: 40 among four 20s counts for a third. */
export function rubricShares(lines: readonly { weight: number }[]): number[] {
    const weights = lines.map((l) => (Number.isFinite(l.weight) ? Math.max(0, l.weight) : 0));
    const total = weights.reduce((sum, w) => sum + w, 0);
    if (total === 0) return weights.map(() => 0);
    const exact = weights.map((w) => (w / total) * 100);
    const shares = exact.map(Math.floor);
    let left = 100 - shares.reduce((sum, s) => sum + s, 0);
    const order = exact
        .map((e, i) => ({ i, rest: e - Math.floor(e) }))
        .sort((a, b) => b.rest - a.rest);
    for (const { i } of order) {
        if (left <= 0) break;
        shares[i] = (shares[i] ?? 0) + 1;
        left--;
    }
    return shares;
}

/** Bar widths for the rubric, relative to the heaviest line so the shape reads at a glance. */
export function weightWidth(weight: number, lines: readonly { weight: number }[]): number {
    const max = Math.max(0, ...lines.map((l) => l.weight));
    return max > 0 ? Math.round((Math.max(0, weight) / max) * 100) : 0;
}

/** The API refuses more (`SearchRules.credits` in api/app/shapes.py). */
export const CREDITS_MAX = 100_000;

function isWhole(n: number, min: number, max: number): boolean {
    return Number.isInteger(n) && n >= min && n <= max;
}

/** What's wrong with an edited part, or null when it can be saved. */
export function sectionProblem(part: PartDraft): string | null {
    switch (part.key) {
        case "role":
            return part.value.title.trim() ? null : "Give the role a title.";
        case "objective": {
            const text = part.value;
            if (!text.trim()) return "Write the objective in a sentence or two.";
            if (text.length > 2000) return "Keep the objective under 2,000 characters.";
            return null;
        }
        case "criteria": {
            const c = part.value;
            if (c.must.length === 0 && c.nice.length === 0 && c.titles.length === 0) {
                return "Add at least one must-have, nice-to-have or title.";
            }
            return null;
        }
        case "rubric": {
            const lines = part.value;
            if (lines.length === 0) return "Add at least one line to score against.";
            if (lines.some((l) => !l.line.trim())) return "Every rubric line needs a name.";
            if (lines.some((l) => !isWhole(l.weight, 0, 100)))
                return "Weights are whole numbers from 0 to 100.";
            if (rubricTotal(lines) === 0) return "At least one line needs a weight above 0.";
            return null;
        }
        case "line":
            return isWhole(part.value, 0, 100)
                ? null
                : "The fit line is a whole number from 0 to 100.";
        case "guidance":
            return part.value.some((g) => g.length > 500)
                ? "Keep each instruction under 500 characters."
                : null;
        case "sequence":
            return sequenceProblem(part.value);
        case "target":
            return isWhole(part.value, 1, 200) ? null : "Use a whole number from 1 to 200.";
        case "credits":
            return isWhole(part.value, 0, CREDITS_MAX)
                ? null
                : "Use a whole number from 0 to 100,000.";
        case "autonomy":
        case "answers":
        case "handoff":
            return null;
    }
}

/** The value sent to the API: trimmed, steps in day order. */
export function cleanSection(part: PartDraft): PartValues[PlanPart] {
    switch (part.key) {
        case "role": {
            const r = part.value;
            return {
                title: r.title.trim(),
                company: r.company.trim(),
                location: r.location.trim(),
                level: r.level.trim(),
                salary: r.salary.trim(),
            };
        }
        case "objective":
            return part.value.trim();
        case "rubric":
            return part.value.map((l) => ({ ...l, line: l.line.trim(), detail: l.detail.trim() }));
        case "sequence":
            return part.value
                .map((s) => ({ ...s, label: s.label.trim() }))
                .sort((a, b) => a.day - b.day);
        default:
            return part.value;
    }
}
