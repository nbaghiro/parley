/* The People screen and a search's Pipeline view: which stages they filter by, and the line each
   person shows. */

import type { PeopleRow, Stage } from "@/lib/api/people";

export type StageFilter = "all" | Stage;

/** The stages in the order a search moves through them, then the ones that leave it. */
const STAGE_ORDER: readonly Stage[] = [
    "new",
    "approved",
    "contacted",
    "replied",
    "interested",
    "handed_off",
    "skipped",
    "declined",
    "bounced",
];

export const FILTER_LABELS: Record<StageFilter, string> = {
    all: "Everyone",
    new: "New",
    approved: "Approved",
    contacted: "Contacted",
    replied: "Replied",
    interested: "Interested",
    handed_off: "Handed off",
    skipped: "Skipped",
    declined: "Declined",
    bounced: "Bounced",
};

/** The pipeline strip on a search's header: label, count key and the filter it opens. */
export const PIPELINE_STRIP: readonly {
    key: "found" | Exclude<Stage, "new" | "skipped" | "declined" | "bounced">;
    label: string;
    filter: StageFilter;
}[] = [
    { key: "found", label: "Found", filter: "all" },
    { key: "approved", label: "Approved", filter: "approved" },
    { key: "contacted", label: "Contacted", filter: "contacted" },
    { key: "replied", label: "Replied", filter: "replied" },
    { key: "interested", label: "Interested", filter: "interested" },
    { key: "handed_off", label: "Handed off", filter: "handed_off" },
];

/** `?stage=` as a filter, or Everyone. */
export function parseFilter(value: string | null | undefined): StageFilter {
    return STAGE_ORDER.find((stage) => stage === value) ?? "all";
}

/** The tabs worth showing: Everyone, then each stage with someone in it, and the one asked for. */
export function filterTabs(
    counts: Partial<Record<Stage, number>>,
    current: StageFilter,
): StageFilter[] {
    return ["all", ...STAGE_ORDER.filter((s) => (counts[s] ?? 0) > 0 || s === current)];
}

/** "Staff Engineer at Lumen Pay", under a name. */
export function roleOf(row: Pick<PeopleRow, "title" | "company">): string {
    return row.title && row.company ? `${row.title} at ${row.company}` : row.title || row.company;
}

/** A paused person's line: "Paused." before what comes next, or `idle` when the next step is
    the pause itself (the workflow shows "Paused" while any pause holds a send). */
export function pausedLine(line: string, idle: string): string {
    return line && line !== "Paused" ? `Paused. ${line}` : idle;
}

/** The line under a person: why nothing happens, or what happens next. */
export function rowStatus(
    row: Pick<PeopleRow, "do_not_contact" | "paused" | "next_step_line" | "search_status">,
): string {
    if (row.do_not_contact) return "Never contact";
    if (row.search_status === "closed") return "Search closed";
    if (row.paused) return pausedLine(row.next_step_line, "Paused");
    return row.next_step_line;
}
