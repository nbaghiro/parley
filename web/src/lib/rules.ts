/* The recruiter's rules (`user.rules`): the defaults every search starts from, the settings that
   belong to the whole account, and the checks the forms run before saving. The shape is the
   API's (schema.d.ts), which returns every field filled in. The API validates again on write. */

import type { Schema } from "@/lib/api/client";
import { validationSentence } from "@/lib/api/http";

export type Rules = Schema<"Rules">;
export type Autonomy = Rules["autonomy"];
export type AnswerIntent = Rules["answers"][number];
export type Step = Rules["sequence"][number];

export const AUTONOMY_LABELS: Record<Autonomy, string> = {
    everything: "Review everything",
    intros: "Approve intros",
    autopilot: "Autopilot",
};

/** The three autonomy levels, as Ground rules and the search header offer them. */
export const AUTONOMY: readonly { id: Autonomy; label: string; desc: string }[] = [
    {
        id: "everything",
        label: AUTONOMY_LABELS.everything,
        desc: "You approve each person, message and answer. Parley sources, scores and drafts.",
    },
    {
        id: "intros",
        label: AUTONOMY_LABELS.intros,
        desc: "You approve each person and their first message. Follow-ups and routine answers go on schedule.",
    },
    {
        id: "autopilot",
        label: AUTONOMY_LABELS.autopilot,
        desc: "You approve only exceptions. Parley sources, writes, follows up and answers routine replies.",
    },
];

/** The reply intents Parley may answer alone under Approve intros and Autopilot. */
export const ANSWER_INTENTS: readonly { id: AnswerIntent; label: string; desc: string }[] = [
    { id: "not_now", label: "Not now", desc: "Parley thanks them and schedules a check-in." },
    {
        id: "question",
        label: "Questions the brief answers",
        desc: "Anything the brief doesn't cover comes to you.",
    },
    {
        id: "opt_out",
        label: "Opt-outs",
        desc: "Parley confirms and adds them to the never-contact list.",
    },
];

const TARGET_MAX = 200;

/** The API refuses more too (`Rules.daily_limit` in api/app/shapes.py). */
const DAILY_LIMIT_MAX = 200;

/** Canada and the US (product.md, Decisions), in the order a recruiter would scan them. */
export const TIME_ZONES: readonly { id: string; label: string }[] = [
    { id: "America/St_Johns", label: "Newfoundland" },
    { id: "America/Halifax", label: "Atlantic" },
    { id: "America/Toronto", label: "Eastern (Toronto)" },
    { id: "America/New_York", label: "Eastern (New York)" },
    { id: "America/Winnipeg", label: "Central (Winnipeg)" },
    { id: "America/Chicago", label: "Central (Chicago)" },
    { id: "America/Regina", label: "Saskatchewan" },
    { id: "America/Edmonton", label: "Mountain (Edmonton)" },
    { id: "America/Denver", label: "Mountain (Denver)" },
    { id: "America/Phoenix", label: "Arizona" },
    { id: "America/Vancouver", label: "Pacific (Vancouver)" },
    { id: "America/Los_Angeles", label: "Pacific (Los Angeles)" },
    { id: "America/Anchorage", label: "Alaska" },
    { id: "Pacific/Honolulu", label: "Hawaii" },
];

/** The browser's own time zone, or null when it can't be read. */
export function browserZone(): string | null {
    try {
        return Intl.DateTimeFormat().resolvedOptions().timeZone;
    } catch {
        return null;
    }
}

/** The browser's zone when Ground rules offers it, for a new account to start in; null
    otherwise, so the account starts on the API's default. */
export function offeredZone(): string | null {
    const zone = browserZone();
    return TIME_ZONES.some((z) => z.id === zone) ? zone : null;
}

const TIME_RE = /^([01]\d|2[0-3]):[0-5]\d$/;

export function isTime(value: string): boolean {
    return TIME_RE.test(value);
}

export type RulesErrors = Partial<
    Record<
        | "daily_limit"
        | "quiet_from"
        | "quiet_to"
        | "tz"
        | "brief_at"
        | "footer_name"
        | "handoff"
        | "target"
        | "sequence"
        | "exclude",
        string
    >
>;

const DOMAIN_RE = /^(?!-)[a-z0-9-]+(\.[a-z0-9-]+)+$/i;

/** What's wrong with a sequence, or null. The API keeps steps 0 to 60 days apart. */
export function sequenceProblem(steps: readonly Step[]): string | null {
    if (steps.length === 0) return "Add at least one step.";
    if (steps.some((s) => !Number.isInteger(s.day) || s.day < 0 || s.day > 60))
        return "Days are whole numbers from 0 to 60.";
    return null;
}

export function validateRules(rules: Rules): RulesErrors {
    const errors: RulesErrors = {};
    const limit = rules.daily_limit;
    if (!Number.isInteger(limit) || limit < 1 || limit > DAILY_LIMIT_MAX) {
        errors.daily_limit = `Use a whole number from 1 to ${String(DAILY_LIMIT_MAX)}.`;
    }
    if (!isTime(rules.quiet_hours.from)) errors.quiet_from = "Use a time like 19:00.";
    if (!isTime(rules.quiet_hours.to)) errors.quiet_to = "Use a time like 08:00.";
    if (!TIME_ZONES.some((z) => z.id === rules.quiet_hours.tz))
        errors.tz = "Choose a time zone in Canada or the US.";
    if (!isTime(rules.brief_at)) errors.brief_at = "Use a time like 07:00.";
    if (rules.footer.name.trim() === "")
        errors.footer_name = "Add the name your emails are signed with.";
    if (rules.handoff.some((h) => h.trim() === ""))
        errors.handoff = "Remove the empty rule or fill it in.";
    if (!Number.isInteger(rules.target) || rules.target < 1 || rules.target > TARGET_MAX) {
        errors.target = `Use a whole number from 1 to ${String(TARGET_MAX)}.`;
    }
    const steps = sequenceProblem(rules.sequence);
    if (steps) errors.sequence = steps;
    const badDomain = rules.exclude.domains.find((d) => !DOMAIN_RE.test(d.trim()));
    if (badDomain !== undefined)
        errors.exclude = `${badDomain || "An empty line"} isn't a domain. Use a form like acme.com.`;
    return errors;
}

/** Which form field a validation error from PUT /api/settings is about, from its `loc`
    (["body", "quiet_hours", "tz"], say). Pydantic's "from" alias and list indexes are handled. */
const FIELD_OF: Record<string, keyof RulesErrors> = {
    daily_limit: "daily_limit",
    "quiet_hours.from": "quiet_from",
    "quiet_hours.to": "quiet_to",
    "quiet_hours.tz": "tz",
    brief_at: "brief_at",
    "footer.name": "footer_name",
    handoff: "handoff",
    target: "target",
    sequence: "sequence",
    exclude: "exclude",
};

/** The API's 422 detail (FastAPI's list of {loc, msg}) as errors under the fields they're about.
    Anything that isn't about a known field is left out; the form's note still shows it. */
export function rulesErrorsFrom(detail: unknown): RulesErrors {
    const errors: RulesErrors = {};
    if (!Array.isArray(detail)) return errors;
    const items: unknown[] = detail;
    for (const item of items) {
        if (!item || typeof item !== "object" || !("loc" in item) || !("msg" in item)) continue;
        const { loc, msg }: { loc: unknown; msg: unknown } = item;
        if (!Array.isArray(loc) || typeof msg !== "string" || !msg) continue;
        const parts: unknown[] = loc;
        const path = parts.filter(
            (part): part is string => typeof part === "string" && part !== "body",
        );
        const field = FIELD_OF[path.join(".")] ?? FIELD_OF[path[0] ?? ""];
        if (!field || errors[field]) continue;
        errors[field] = validationSentence(msg);
    }
    return errors;
}

/** Trimmed, without blanks or repeats (case aside). */
function uniqueLines(lines: readonly string[], lower = false): string[] {
    const seen = new Set<string>();
    const out: string[] = [];
    for (const raw of lines) {
        const text = lower ? raw.trim().toLowerCase() : raw.trim();
        const key = text.toLowerCase();
        if (text && !seen.has(key)) {
            seen.add(key);
            out.push(text);
        }
    }
    return out;
}

/** Trim free text, drop duplicates and put the sequence in day order before saving. */
export function cleanRules(rules: Rules): Rules {
    return {
        ...rules,
        handoff: uniqueLines(rules.handoff),
        sequence: [...rules.sequence]
            .map((s) => ({ ...s, label: s.label.trim() }))
            .sort((a, b) => a.day - b.day),
        exclude: {
            companies: uniqueLines(rules.exclude.companies),
            domains: uniqueLines(rules.exclude.domains, true),
        },
        footer: { name: rules.footer.name.trim(), address: rules.footer.address.trim() },
    };
}

/** The line under the composer that says what Parley may do on its own. */
export function autonomyLine(autonomy: Autonomy): string {
    if (autonomy === "everything") return "You approve every person, message and answer";
    if (autonomy === "autopilot") return "Autopilot: you approve only exceptions";
    return "You approve each person and their intro. Follow-ups send on schedule";
}

/** The note under a composer: what's sent without the recruiter, at this autonomy level. */
export function sendingNote(autonomy: Autonomy): string {
    if (autonomy === "everything") return "Nothing is sent to a candidate until you approve it.";
    if (autonomy === "autopilot")
        return "Every send waits a short grace period you can cancel, apart from a closing note you accept, which goes at once. Pause stops everything.";
    return "Intros wait for your approval. Every send has a short grace period you can cancel, apart from a closing note you accept, which goes at once.";
}

/** "3 steps over 7 days" for a sequence. */
export function sequenceSummary(steps: readonly Step[]): string {
    if (steps.length === 0) return "No steps yet";
    const last = Math.max(...steps.map((s) => s.day));
    const n = `${String(steps.length)} step${steps.length === 1 ? "" : "s"}`;
    return last === 0 ? `${n} on day 0` : `${n} over ${String(last)} day${last === 1 ? "" : "s"}`;
}

/** Whole minutes after midnight, for "is it inside quiet hours" style checks. */
function minutesOf(time: string): number {
    const [h, m] = time.split(":").map(Number);
    return (h ?? 0) * 60 + (m ?? 0);
}

/** Length of the quiet window in hours, wrapping past midnight (19:00 to 08:00 is 13). */
export function quietHoursLength(from: string, to: string): number {
    const span = (minutesOf(to) - minutesOf(from) + 1440) % 1440;
    return Math.round((span / 60) * 10) / 10;
}

/** A number typed into a field: NaN while it's empty (so the field can be cleared), and the last
    good value when the text isn't a number. */
export function numberOr(value: string, fallback: number): number {
    if (value.trim() === "") return Number.NaN;
    const n = Number(value);
    return Number.isFinite(n) ? n : fallback;
}
