/* The proposal card's logic: what Parley suggests changing on a search, as lines the recruiter
   can read before accepting. Brief sections and rules both arrive under `change`. */

import type { Schema } from "@/lib/api/client";
import { AUTONOMY_LABELS, sequenceSummary, type Autonomy, type Step } from "@/lib/rules";

export type ProposalData = Schema<"ProposalCard">;

export function asProposal(data: unknown): ProposalData | null {
  if (!data || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  if (typeof d.decision_id !== "string" || typeof d.why !== "string" || typeof d.status !== "string") return null;
  return { ...(data as ProposalData), change: d.change && typeof d.change === "object" ? (d.change as Record<string, unknown>) : {} };
}

function list(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

/** One line per changed part, for example "Rubric: Payments domain 40%, Python 20%". */
export function changeLines(change: Record<string, unknown>): string[] {
  const out: string[] = [];
  for (const [key, value] of Object.entries(change)) {
    switch (key) {
      case "rubric": {
        const lines = Array.isArray(value) ? value : [];
        const parts = lines.flatMap((l) => {
          const r = l && typeof l === "object" ? (l as { line?: unknown; weight?: unknown }) : {};
          return typeof r.line === "string" ? [`${r.line} ${typeof r.weight === "number" ? `${r.weight}%` : ""}`.trim()] : [];
        });
        out.push(`Rubric: ${parts.join(", ")}`);
        break;
      }
      case "line":
        out.push(`Fit line: ${String(value)}`);
        break;
      case "target":
        out.push(`People in outreach: ${String(value)}`);
        break;
      case "credits":
        out.push(`Provider credits: ${String(value)}`);
        break;
      case "autonomy":
        out.push(`Autonomy: ${AUTONOMY_LABELS[value as Autonomy] ?? String(value)}`);
        break;
      case "sequence":
        out.push(`Sequence: ${sequenceSummary(Array.isArray(value) ? (value as Step[]) : [])}`);
        break;
      case "handoff":
      case "guidance":
        out.push(`${key === "handoff" ? "Hand off when" : "Guidance"}: ${list(value).join("; ")}`);
        break;
      case "criteria": {
        const c = value && typeof value === "object" ? (value as Record<string, unknown>) : {};
        const must = list(c.must);
        const exclude = list(c.exclude);
        out.push(`Who to look for${must.length ? `: must have ${must.join(", ")}` : ""}${exclude.length ? `; leave out ${exclude.join(", ")}` : ""}`);
        break;
      }
      default:
        out.push(`${key.charAt(0).toUpperCase()}${key.slice(1).replace(/_/g, " ")}: ${typeof value === "string" || typeof value === "number" ? String(value) : "changed"}`);
    }
  }
  return out;
}

/** What a proposal that's been answered says in its footer. */
export function proposalOutcome(p: Pick<ProposalData, "status" | "accepted">): string {
  if (p.status === "withdrawn") return "Parley withdrew this suggestion.";
  if (p.status === "resolved") return p.accepted ? "Accepted." : "Dismissed.";
  return "";
}
