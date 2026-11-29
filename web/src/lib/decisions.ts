/* Recent decisions (plan 13 M6, d2's Ground rules): the log rows that record a choice, by the
   recruiter or by Parley. The API picks them (`GET /api/log?decisions=true`, the verbs in
   `app.activity.DECISION_VERBS`) and words them (`who`, `text` and `why` on each entry), so a
   page always holds decisions however many other rows (imports, scoring, drafting) are newer,
   and the wording lives in one place. */

import { api, type Schema } from "@/lib/api/client";
import { unwrap } from "@/lib/api/http";

export type LogEntry = Schema<"LogEntry">;

export type Decision = { id: string; at: string; who: string; what: string; why: string };

export type DecisionPage = { decisions: Decision[]; before: string | null };

/** One entry as a decision, or null for one the API has no words for. */
export function toDecision(entry: LogEntry): Decision | null {
  const what = entry.text?.trim();
  if (!what) return null;
  return { id: entry.id, at: entry.created_at, who: entry.who, what, why: entry.why?.trim() ?? "" };
}

/** A page of decisions, newest first; pass the last page's `before` for the next one. */
export async function getDecisions(before: string | null, limit: number, signal?: AbortSignal): Promise<DecisionPage> {
  const query: { decisions: boolean; limit: number; before?: string } = { decisions: true, limit };
  if (before) query.before = before;
  const page = await unwrap(api.GET("/api/log", { params: { query }, signal }));
  return {
    decisions: (page.entries ?? []).flatMap((e) => toDecision(e) ?? []),
    before: typeof page.before === "string" ? page.before : null,
  };
}
