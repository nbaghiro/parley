/* The proposal card's logic: what Parley suggests changing on a search, as lines the recruiter
   can read before accepting. Brief sections and rules both arrive under `change`. */

import type { CardOf } from "@/lib/api/conversation";
import { AUTONOMY, sequenceSummary, type Step } from "@/lib/rules";

function list(value: unknown): string[] {
    return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

function isObject(value: unknown): value is object {
    return typeof value === "object" && value !== null;
}

function isStep(value: unknown): value is Step {
    return (
        isObject(value) &&
        "day" in value &&
        typeof value.day === "number" &&
        "label" in value &&
        typeof value.label === "string" &&
        "channel" in value &&
        (value.channel === "email" || value.channel === "linkedin")
    );
}

function rubricPart(value: unknown): string[] {
    if (!isObject(value) || !("line" in value) || typeof value.line !== "string") return [];
    const weight =
        "weight" in value && typeof value.weight === "number" ? `${String(value.weight)}%` : "";
    return [`${value.line} ${weight}`.trim()];
}

function plain(value: unknown): string {
    return typeof value === "string" || typeof value === "number" ? String(value) : "changed";
}

/** One line per changed part, for example "Rubric: Payments domain 40%, Python 20%". */
export function changeLines(change: CardOf<"proposal">["change"]): string[] {
    const out: string[] = [];
    for (const [key, value] of Object.entries(change)) {
        switch (key) {
            case "rubric": {
                const parts: unknown[] = Array.isArray(value) ? value : [];
                out.push(`Rubric: ${parts.flatMap(rubricPart).join(", ")}`);
                break;
            }
            case "line":
                out.push(`Fit line: ${plain(value)}`);
                break;
            case "target":
                out.push(`People in outreach: ${plain(value)}`);
                break;
            case "credits":
                out.push(`Provider credits: ${plain(value)}`);
                break;
            case "autonomy":
                out.push(
                    `Autonomy: ${AUTONOMY.find((a) => a.id === value)?.label ?? plain(value)}`,
                );
                break;
            case "sequence":
                out.push(
                    `Sequence: ${sequenceSummary(Array.isArray(value) ? value.filter(isStep) : [])}`,
                );
                break;
            case "handoff":
            case "guidance":
                out.push(
                    `${key === "handoff" ? "Hand off when" : "Guidance"}: ${list(value).join("; ")}`,
                );
                break;
            case "criteria": {
                const must = isObject(value) && "must" in value ? list(value.must) : [];
                const exclude = isObject(value) && "exclude" in value ? list(value.exclude) : [];
                out.push(
                    `Who to look for${must.length ? `: must have ${must.join(", ")}` : ""}${exclude.length ? `; leave out ${exclude.join(", ")}` : ""}`,
                );
                break;
            }
            default:
                out.push(
                    `${key.charAt(0).toUpperCase()}${key.slice(1).replace(/_/g, " ")}: ${plain(value)}`,
                );
        }
    }
    return out;
}

/** What a proposal that's been answered says in its footer. */
export function proposalOutcome(p: Pick<CardOf<"proposal">, "status" | "accepted">): string {
    if (p.status === "withdrawn") return "Parley withdrew this suggestion.";
    if (p.status === "resolved") return p.accepted ? "Accepted." : "Dismissed.";
    return "";
}
