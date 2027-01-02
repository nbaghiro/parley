/* The people and person cards' logic: which decisions the recruiter can make from a card, and
   the labels each part shows. */

import type { Schema } from "@/lib/api/client";
import type { CardOf } from "@/lib/api/conversation";
import type { Stage } from "@/lib/api/people";

type Person = CardOf<"person">;
type Verdict = Person["verdicts"][number];
type VerdictResult = NonNullable<Verdict["result"]>;
type DoNotContact = NonNullable<Person["do_not_contact"]>;
type Origin = Person["origin"];
type CareerItem = Person["profile"]["career"][number];

/** The API's `reach.email_status`: derived from the address until it's verified. */
export type EmailStatus = Schema<"Reach">["email_status"];
export type ReachEmail = Schema<"ReachEmail">;

/** What each card decision does to the stage (api/app/candidates.py): undo puts an approved or
    skipped person back to waiting. */
export function canDecide(stage: Stage, decision: "approve" | "skip" | "undo"): boolean {
    if (decision === "approve") return stage === "new" || stage === "skipped";
    if (decision === "skip") return stage === "new" || stage === "approved";
    return stage === "approved" || stage === "skipped";
}

export const STAGE_LABELS: Record<Stage, string> = {
    new: "New",
    approved: "Approved",
    skipped: "Skipped",
    contacted: "Contacted",
    replied: "Replied",
    interested: "Interested",
    declined: "Declined",
    bounced: "Bounced",
    handed_off: "Handed off",
};

export const DO_NOT_CONTACT_LABELS: Record<DoNotContact, string> = {
    opted_out: "Unsubscribed. Parley won't contact them again.",
    bounced: "Their address bounced. Parley won't email them again.",
    complained: "Marked an email as spam. Parley won't contact them again.",
    by_you: "On your never-contact list.",
};

/** "fit 92" or "not scored yet", for labels. */
export function fitLabel(fit: number | null): string {
    return fit === null ? "not scored yet" : `fit ${String(fit)}`;
}

/** "Staff Engineer at Lumen Pay · 9 yrs · Toronto", under a name. */
export function roleLine(p: {
    title: string;
    company: string;
    years: number | null;
    location: string;
}): string {
    const role = p.title && p.company ? `${p.title} at ${p.company}` : p.title || p.company;
    const years = p.years !== null && p.years > 0 ? yearsLabel(p.years) : "";
    return [role, years, p.location].filter(Boolean).join(" · ");
}

function yearsLabel(years: number): string {
    const n = Math.round(years);
    return `${String(n)} yr${n === 1 ? "" : "s"}`;
}

/** The people card's title: "2 proposed people", "1 approved person". */
export function peopleTitle(filter: CardOf<"people">["filter"], total: number): string {
    const noun = total === 1 ? "person" : "people";
    if (filter === "all") return total === 1 ? "1 person" : `${String(total)} people`;
    return `${String(total)} ${filter} ${noun}`;
}

/** The footer of a people card on a closed search, in place of Approve and Skip. */
export const PEOPLE_CLOSED = "This search is closed, so its people can't change.";

/** What the people card says when it has no rows. */
export function peopleEmpty(filter: CardOf<"people">["filter"]): string {
    if (filter === "proposed")
        return "No one is waiting for your approval. New people appear here after the next search run.";
    return "No one here yet.";
}

/** "top 4 shown" when the card holds fewer rows than the total. */
export function shownLabel(shown: number, total: number): string {
    return shown > 0 && shown < total ? `top ${String(shown)} shown` : "";
}

/** "1 selected", "+8 more · 2 selected" for the people card's footer. */
export function selectionNote(
    selected: number,
    shown: number,
    total: number,
    approvable = selected,
): string {
    const more = total > shown ? `+${String(total - shown)} more · ` : "";
    const some = approvable < selected ? ` · ${String(approvable)} can be approved` : "";
    return `${more}${String(selected)} selected${some}`;
}

/** What happened after a decision ran on one or several people. */
export function actedNote(verb: "approve" | "skip" | "undo", count: number): string {
    const who = count === 1 ? "1 person" : `${String(count)} people`;
    if (verb === "approve") return `Approved ${who}.`;
    if (verb === "skip") return `Skipped ${who}.`;
    return `Moved ${who} back to waiting.`;
}

export const EMAIL_LABELS: Record<EmailStatus, string> = {
    verified: "Verified address",
    found: "Found, not verified yet",
    risky: "Found, may bounce",
    invalid: "Address doesn't accept mail",
    missing: "Not found yet",
};

/** Under an address when the person has several: its kind, and whether Parley writes to it
    first. */
export function addressKind(e: ReachEmail, first: boolean): string {
    const kind = e.kind === "personal" ? "Personal" : "Work";
    return first ? `${kind}, used first` : kind;
}

export function resultLabel(result: VerdictResult | null): string {
    return result ?? "not scored";
}

const ORIGIN_LABELS: Record<Origin["kind"], string> = {
    paste: "Pasted profile",
    pdf: "LinkedIn profile PDF",
    export: "LinkedIn CSV export",
    pdl: "People Data Labs",
};

export function originLabel(
    origin: Pick<Origin, "kind" | "fetched_at">,
    now: Date = new Date(),
): string {
    const source = ORIGIN_LABELS[origin.kind];
    const date = new Date(origin.fetched_at);
    if (Number.isNaN(date.getTime())) return source;
    const opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" };
    if (date.getFullYear() !== now.getFullYear()) opts.year = "numeric";
    return `${source}, ${date.toLocaleDateString("en-US", opts)}`;
}

/** "2021 to now", "2016 to 2019", "2019" for a career line. */
export function careerRange(item: Pick<CareerItem, "from" | "to">): string {
    if (!item.from && !item.to) return "";
    if (!item.to) return item.from ? `${item.from} to now` : "";
    if (!item.from) return `Until ${item.to}`;
    return item.from === item.to ? item.from : `${item.from} to ${item.to}`;
}

/** The stage line on a person, amber only while they wait on the recruiter. An open hand-off
    waits on the recruiter whatever stage the person is at, until they mark it done. */
export function stageNote(p: Pick<Person, "stage" | "proposed" | "can_resolve" | "handoff_why">): {
    text: string;
    need: boolean;
} {
    if (p.handoff_why) return { text: "Handed to you", need: true };
    if (p.stage === "new")
        return p.proposed
            ? { text: "Waiting for your approval", need: true }
            : { text: "Below the fit line", need: false };
    if (p.stage === "handed_off")
        return {
            text: p.can_resolve ? "Handed to you" : STAGE_LABELS.handed_off,
            need: p.can_resolve,
        };
    return { text: STAGE_LABELS[p.stage], need: false };
}

/** The person card's key for a candidate. */
export function personKey(candidateId: string): string {
    return `person:candidate:${candidateId}`;
}
