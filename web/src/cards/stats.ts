/* The stats card (plan 5, M6): the funnel, the reply rate and a 12-day trend, for one search
   (`stats:search:<id>`) or for every open search the recruiter runs (`stats:user:<id>`), which
   adds a row per search. No actions.

   The data is the API's `StatsCard` (api/app/cards/stats.py), typed from the generated OpenAPI
   schema, so a renamed field fails `tsc` after `make gen-api` instead of drawing a short funnel.
   Data that doesn't have the card's shape at run time renders as an unknown card. */

import type { components } from "@/lib/api/schema";

export type StatsCardData = components["schemas"]["StatsCard"];
export type SearchStatsData = components["schemas"]["SearchStats"];
export type Funnel = components["schemas"]["FunnelOut"];
export type FunnelKey = keyof Funnel;

export type FunnelRow = { key: FunnelKey; label: string; count: number };

/** The funnel's steps, in order, with the labels the card shows. */
export const FUNNEL: readonly { key: FunnelKey; label: string }[] = [
  { key: "sourced", label: "Sourced" },
  { key: "qualified", label: "Qualified" },
  { key: "contacted", label: "Contacted" },
  { key: "replied", label: "Replied" },
  { key: "interested", label: "Interested" },
  { key: "handed_off", label: "Handed off" },
];

/** The trend is always this many days, padded with zeros in front when fewer arrive. */
export const TREND_DAYS = 12;

function isFunnel(value: unknown): value is Funnel {
  if (!value || typeof value !== "object") return false;
  const v = value as Record<string, unknown>;
  return FUNNEL.every((f) => typeof v[f.key] === "number");
}

function isNumbers(value: unknown): value is number[] {
  return Array.isArray(value) && value.every((n) => typeof n === "number");
}

function isSearchRow(value: unknown): value is SearchStatsData {
  if (!value || typeof value !== "object") return false;
  const v = value as Record<string, unknown>;
  return typeof v.search_id === "string" && typeof v.title === "string" && isFunnel(v.funnel) && isNumbers(v.trend);
}

/** The card's data when it has the API's shape, otherwise null. */
export function asStatsCard(data: unknown): StatsCardData | null {
  if (!data || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  if (d.scope !== "search" && d.scope !== "user") return null;
  if (typeof d.title !== "string" || !isFunnel(d.funnel) || !isNumbers(d.trend)) return null;
  if (!Array.isArray(d.searches) || !d.searches.every(isSearchRow)) return null;
  return data as StatsCardData;
}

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

/** The table's columns for one search. */
export function searchRow(s: SearchStatsData): { qualified: number; contacted: number; replied: number } {
  return { qualified: s.funnel.qualified, contacted: s.funnel.contacted, replied: s.funnel.replied };
}

/** Whether there's anything to count yet. */
export function isEmpty(card: StatsCardData): boolean {
  return FUNNEL.every((f) => card.funnel[f.key] === 0) && card.searches.length === 0;
}

/** "4 replies in the last 12 days". */
export function trendLabel(trend: readonly number[]): string {
  const total = trend.reduce((s, v) => s + v, 0);
  return `${total} repl${total === 1 ? "y" : "ies"} in the last ${TREND_DAYS} days`;
}
