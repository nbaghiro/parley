/* Decisions: everything Parley has asked the recruiter, open or answered. Open decisions are
   Needs you; resolved ones are the record behind "Recent decisions" on Ground rules. Answering
   one runs the same card action as its button, so the API applies the change and wakes the
   workflow that was waiting. The API words each answered one (`text`), so the wording lives in
   one place. */

import { api, type Schema } from "./client";
import { unwrap } from "./http";

export type DecisionRow = Schema<"DecisionOut">;
type DecisionAnswer = Schema<"ResolveMany">["answer"];

export interface Decision {
    id: string;
    at: string;
    what: string;
    search: string;
}

/** One resolved row as a line, or null for one the API has no words for. */
export function toDecision(row: DecisionRow): Decision | null {
    const what = row.text.trim();
    if (!what) return null;
    return { id: row.id, at: row.resolved_at ?? row.created_at, what, search: row.search_title };
}

/** A page of answered decisions, newest first; pass the last page's `before` for the next one. */
export async function getDecisions(
    before: string | null,
    limit: number,
    signal?: AbortSignal,
): Promise<{ decisions: Decision[]; before: string | null }> {
    const query = { status: "resolved" as const, limit };
    const page = await unwrap(
        api.GET("/api/decisions", {
            params: { query: before ? { ...query, before } : query },
            signal,
        }),
    );
    return { decisions: page.decisions.flatMap((d) => toDecision(d) ?? []), before: page.before };
}

/** Answer several decisions the same way, all or none. */
export function resolveDecisions(
    ids: readonly string[],
    answer: DecisionAnswer,
): Promise<Schema<"Resolved">> {
    return unwrap(api.POST("/api/decisions/resolve", { body: { decision_ids: [...ids], answer } }));
}
