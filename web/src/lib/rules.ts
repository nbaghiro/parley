/* The recruiter's rules (`user.rules`, plan 4.2): defaults, and the checks the Settings form runs
   before saving. The shape is the API's (schema.d.ts), which returns every field filled in. The
   API validates again on write. */

import type { Schema } from "@/lib/api/client";

export type Rules = Schema<"Rules-Output">;
export type Approval = Rules["approval"];

/** The API refuses more too (`Rules.daily_limit` in api/app/shapes.py). */
export const DAILY_LIMIT_MAX = 200;

/** Canada and the US (plan section 1), in the order a recruiter would scan them. */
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

export const DEFAULT_HANDOFF = ["asks about pay", "asks to speak to a person", "wants to reschedule"];

/** The browser's zone when it's one we list, otherwise Toronto. */
export function defaultTimeZone(detected?: string): string {
  const tz = detected ?? safeDetectedZone();
  return TIME_ZONES.some((z) => z.id === tz) ? (tz as string) : "America/Toronto";
}

function safeDetectedZone(): string | undefined {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone;
  } catch {
    return undefined;
  }
}

export function defaultRules(name = "", tz = defaultTimeZone()): Rules {
  return {
    approval: "every_message",
    daily_limit: 40,
    quiet_hours: { from: "19:00", to: "08:00", tz },
    handoff: [...DEFAULT_HANDOFF],
    footer: { name, address: "" },
    brief_at: "07:00",
  };
}

const TIME_RE = /^([01]\d|2[0-3]):[0-5]\d$/;

export function isTime(value: string): boolean {
  return TIME_RE.test(value);
}

export type RulesErrors = Partial<
  Record<"daily_limit" | "quiet_from" | "quiet_to" | "tz" | "brief_at" | "footer_name" | "handoff", string>
>;

export function validateRules(rules: Rules): RulesErrors {
  const errors: RulesErrors = {};
  const limit = rules.daily_limit;
  if (!Number.isInteger(limit) || limit < 1 || limit > DAILY_LIMIT_MAX) {
    errors.daily_limit = `Use a whole number from 1 to ${DAILY_LIMIT_MAX}.`;
  }
  if (!isTime(rules.quiet_hours.from)) errors.quiet_from = "Use a time like 19:00.";
  if (!isTime(rules.quiet_hours.to)) errors.quiet_to = "Use a time like 08:00.";
  // The same start and end mean no quiet hours, as the API reads them (api/app/checks.py).
  if (!TIME_ZONES.some((z) => z.id === rules.quiet_hours.tz)) errors.tz = "Choose a time zone in Canada or the US.";
  if (!isTime(rules.brief_at)) errors.brief_at = "Use a time like 07:00.";
  if (rules.footer.name.trim() === "") errors.footer_name = "Add the name your emails are signed with.";
  if (rules.handoff.some((h) => h.trim() === "")) errors.handoff = "Remove the empty rule or fill it in.";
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
};

/** The API's 422 detail (FastAPI's list of {loc, msg}) as errors under the fields they're about.
    Anything that isn't about a known field is left out; the form's note still shows it. */
export function rulesErrorsFrom(detail: unknown): RulesErrors {
  const errors: RulesErrors = {};
  if (!Array.isArray(detail)) return errors;
  for (const item of detail) {
    if (!item || typeof item !== "object") continue;
    const { loc, msg } = item as { loc?: unknown; msg?: unknown };
    if (!Array.isArray(loc) || typeof msg !== "string" || !msg) continue;
    const path = loc.filter((part): part is string => typeof part === "string" && part !== "body");
    const field = FIELD_OF[path.join(".")] ?? FIELD_OF[path[0] ?? ""];
    if (!field || errors[field]) continue;
    const text = msg.replace(/^Value error,\s*/i, "").trim();
    const sentence = text.charAt(0).toUpperCase() + text.slice(1);
    errors[field] = /[.!?]$/.test(sentence) ? sentence : `${sentence}.`;
  }
  return errors;
}

/** Trim free text and drop duplicate hand-off rules before saving. */
export function cleanRules(rules: Rules): Rules {
  const seen = new Set<string>();
  const handoff: string[] = [];
  for (const h of rules.handoff) {
    const text = h.trim();
    const key = text.toLowerCase();
    if (text && !seen.has(key)) {
      seen.add(key);
      handoff.push(text);
    }
  }
  return {
    ...rules,
    handoff,
    footer: { name: rules.footer.name.trim(), address: rules.footer.address.trim() },
  };
}

export function rulesEqual(a: Rules, b: Rules): boolean {
  return JSON.stringify(cleanRules(a)) === JSON.stringify(cleanRules(b));
}

/** The line under the composer that says what Parley may do on its own. */
export function approvalLine(approval: Approval): string {
  return approval === "intro_only"
    ? "You approve each intro, and follow-ups send on schedule"
    : "You approve every message before it sends";
}

/** Whole minutes after midnight, for "is it inside quiet hours" style checks. */
export function minutesOf(time: string): number {
  const [h, m] = time.split(":").map(Number);
  return (h ?? 0) * 60 + (m ?? 0);
}

/** Length of the quiet window in hours, wrapping past midnight (19:00 to 08:00 is 13). */
export function quietHoursLength(from: string, to: string): number {
  const span = (minutesOf(to) - minutesOf(from) + 1440) % 1440;
  return Math.round((span / 60) * 10) / 10;
}
