/* The stats card (product.md, Cards): the funnel, the reply rate and a 12-day trend, for one search
   (`stats:search:<id>`) or for every open search the recruiter runs (`stats:user:<id>`), which
   adds a row per search. No actions. */

import type { CardOf } from "@/lib/api/conversation";

type Funnel = CardOf<"stats">["funnel"];
type FunnelKey = keyof Funnel;

interface FunnelRow {
    key: FunnelKey;
    label: string;
    count: number;
}

/** The funnel's steps, in order, with the labels the card shows. */
const FUNNEL: readonly { key: FunnelKey; label: string }[] = [
    { key: "sourced", label: "Sourced" },
    { key: "qualified", label: "Qualified" },
    { key: "contacted", label: "Contacted" },
    { key: "replied", label: "Replied" },
    { key: "interested", label: "Interested" },
    { key: "handed_off", label: "Handed off" },
];

/** The trend is always this many days, padded with zeros in front when fewer arrive. */
export const TREND_DAYS = 12;

export function funnelRows(funnel: Funnel): FunnelRow[] {
    return FUNNEL.map((f) => ({ ...f, count: funnel[f.key] }));
}

/** Exactly `TREND_DAYS` values, the latest last. */
export function trendOf(values: readonly number[]): number[] {
    const last = values.slice(-TREND_DAYS).map((n) => Math.max(0, n));
    return [...Array<number>(Math.max(0, TREND_DAYS - last.length)).fill(0), ...last];
}

/** A funnel bar's width as a share of the first row, never under 2% so a zero still shows. */
export function barWidth(count: number, first: number): number {
    if (first <= 0) return 2;
    return Math.max(2, Math.min(100, (count / first) * 100));
}

/** Whether there's anything to count yet. */
export function isEmpty(card: CardOf<"stats">): boolean {
    return FUNNEL.every((f) => card.funnel[f.key] === 0) && card.searches.length === 0;
}

/** "4 replies in the last 12 days". */
export function trendLabel(trend: readonly number[]): string {
    const total = trend.reduce((s, v) => s + v, 0);
    return `${String(total)} repl${total === 1 ? "y" : "ies"} in the last ${String(TREND_DAYS)} days`;
}
