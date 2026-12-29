/* Recent decisions on Ground rules: what the recruiter answered, newest first, from the resolved
   decision rows. The API words each one (`text`), so the wording lives in one place. */

import { listDecisions, type DecisionRow } from "@/lib/api/decisions";

export interface Decision {
    id: string;
    at: string;
    what: string;
    search: string;
}

interface DecisionPage {
    decisions: Decision[];
    before: string | null;
}

/** One resolved row as a line, or null for one the API has no words for. */
export function toDecision(row: DecisionRow): Decision | null {
    const what = row.text.trim();
    if (!what) return null;
    return { id: row.id, at: row.resolved_at ?? row.created_at, what, search: row.search_title };
}

/** A page of decisions, newest first; pass the last page's `before` for the next one. */
export async function getDecisions(
    before: string | null,
    limit: number,
    signal?: AbortSignal,
): Promise<DecisionPage> {
    const page = await listDecisions({ status: "resolved", before, limit }, signal);
    return { decisions: page.decisions.flatMap((d) => toDecision(d) ?? []), before: page.before };
}
