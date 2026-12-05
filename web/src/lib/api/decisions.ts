/* Decisions: everything Parley has asked the recruiter, open or answered. Open decisions are
   Needs you; resolved ones are the record behind "Recent decisions" on Ground rules. Answering
   one runs the same card action as its button, so the API applies the change and wakes the
   workflow that was waiting. */

import { api, type Schema } from "./client";
import { unwrap } from "./http";

export type DecisionRow = Schema<"DecisionOut">;
export type DecisionKind = DecisionRow["kind"];
export type DecisionAnswer = Schema<"Resolve">["answer"];

export type DecisionPage = { decisions: DecisionRow[]; before: string | null };

export async function listDecisions(
  query: { status: "open" | "resolved"; search?: string; kind?: DecisionKind; before?: string | null; limit?: number },
  signal?: AbortSignal,
): Promise<DecisionPage> {
  const { before, ...rest } = query;
  const page = await unwrap(api.GET("/api/decisions", { params: { query: before ? { ...rest, before } : rest }, signal }));
  return { decisions: page.decisions, before: page.before };
}

/** Answer several decisions the same way, all or none. */
export function resolveDecisions(ids: readonly string[], answer: DecisionAnswer): Promise<Schema<"Resolved">> {
  return unwrap(api.POST("/api/decisions/resolve", { body: { decision_ids: [...ids], answer } }));
}
