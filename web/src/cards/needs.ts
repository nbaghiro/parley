/* The needs card: what's waiting on the recruiter, as a count and one line each for hand-offs,
   replies, messages, people, suggestions and connections. Its ref is the recruiter (`needs:user:<id>`, or
   `needs:user:<id>:<search id>` for one search).

   `open` is navigation, as on the people card (product.md, Cards): the web goes to Needs you
   itself, on the tab for that group, and never posts `open`. */

import type { CardOf } from "@/lib/api/conversation";
import { KINDS, type NeedKind, type Tab } from "@/lib/needs";

interface NeedLine {
    key: NeedKind;
    count: number;
    /** "people to approve", agreeing with the count. */
    label: string;
    /** One line about what's waiting, from the API: "For Priya, Marcus and Elena". */
    detail: string;
    /** The Needs you tab this line opens. */
    tab: Tab;
}

interface NeedsData {
    total: number;
    lines: NeedLine[];
}

const LABELS: Record<NeedKind, [string, string]> = {
    handoffs: ["person handed to you", "people handed to you"],
    replies: ["reply to answer", "replies to answer"],
    drafts: ["message to approve", "messages to approve"],
    people: ["person to review", "people to review"],
    proposals: ["suggestion", "suggestions"],
    connections: ["connection to fix", "connections to fix"],
};

export function lineLabel(key: NeedKind, count: number): string {
    const [one, many] = LABELS[key];
    return count === 1 ? one : many;
}

/** Where a line's Open goes: Needs you on that line's tab. */
export function needsHref(tab: Tab): string {
    return tab === "all" ? "/needs" : `/needs?tab=${tab}`;
}

/** The lines worth showing (groups with something in them), most urgent first, as on Needs you. */
export function toNeedsData(card: CardOf<"needs">): NeedsData {
    const byKey = new Map(card.groups.map((g) => [g.key, g]));
    const lines = KINDS.flatMap((key): NeedLine[] => {
        const group = byKey.get(key);
        if (!group || group.count <= 0) return [];
        return [
            {
                key,
                count: group.count,
                label: lineLabel(key, group.count),
                detail: group.line,
                tab: key,
            },
        ];
    });
    return { total: card.total, lines };
}

/** "3 items", "1 item", or "Nothing waiting". */
export function itemsLabel(total: number): string {
    if (total <= 0) return "Nothing waiting";
    return `${String(total)} item${total === 1 ? "" : "s"}`;
}
