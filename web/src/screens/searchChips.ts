import type { Search } from "@/lib/api/conversation";

// A search younger than this has had no night to report on.
const A_DAY = 24 * 60 * 60 * 1000;

/** Suggestions under a search's composer, from what the search holds now. The fit-line one starts
    from the search's own line: a draft is offered a higher bar, a running search a lower one.
    "What happened overnight?" waits until the search has run for a day, and "Find more people
    like the ones I approved" until someone was approved. A suggestion the plan's guidance already
    holds isn't offered again. */
export function searchChips(search: Search, now: Date): string[] {
    const plain = (text: string) => text.trim().replace(/\.$/, "").toLowerCase();
    const held = new Set(search.brief.guidance.value.map(plain));
    return byStatus(search, now).filter((chip) => !held.has(plain(chip)));
}

function byStatus(search: Search, now: Date): string[] {
    const line = search.brief.line.value;
    const fit = (verb: string, to: number) =>
        to >= 0 && to <= 100 ? [`${verb} the fit line to ${String(to)}`] : [];
    switch (search.status) {
        case "draft":
            return [...fit("Raise", line + 5), "Never mention the salary range"];
        case "running": {
            const started = search.started_at ? Date.parse(search.started_at) : now.getTime();
            return [
                ...(now.getTime() - started >= A_DAY ? ["What happened overnight?"] : []),
                ...(approvedEver(search.pipeline) > 0
                    ? ["Find more people like the ones I approved"]
                    : []),
                ...fit("Lower", line - 5),
            ];
        }
        case "paused":
            return ["What's waiting while this is paused?"];
        case "closed":
            return [];
    }
}

/** The people the recruiter approved, wherever they are now. Declined is left out: a never-contact
    entry declines someone at any stage, new included, so it doesn't say they were approved. */
function approvedEver(p: Search["pipeline"]): number {
    return p.approved + p.contacted + p.replied + p.interested + p.handed_off;
}
