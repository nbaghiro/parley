/* The needs card (plan 5, M6): what's waiting on the recruiter, as a count and one line each for
   replies, people, drafts, hand-offs and checks. Its ref is the recruiter (`needs:user:<id>`, or
   `needs:user:<id>:<search id>` for one search).

   The data is the API's `NeedsCard` (api/app/cards/needs.py), typed from the generated OpenAPI
   schema, so a renamed field fails `tsc` after `make gen-api` instead of drawing an empty card.
   Data that doesn't have the card's shape at run time renders as an unknown card.

   `open` is navigation, as on the people card (plan 5): the web goes to Needs you itself, on the
   tab for that group, and never posts `open`. */

import type { components } from "@/lib/api/schema";
import type { Tab } from "@/lib/needs";

export type NeedsCardData = components["schemas"]["NeedsCard"];
export type NeedLineData = components["schemas"]["NeedLine"];
export type NeedGroup = NeedLineData["key"];

export type NeedLine = {
  key: NeedGroup;
  count: number;
  /** "people to approve", agreeing with the count. */
  label: string;
  /** One line about what's waiting, from the API: "For Priya, Marcus and Elena". */
  detail: string;
  /** The Needs you tab this line opens. */
  tab: Tab;
};

export type NeedsData = { total: number; lines: NeedLine[] };

/** The order lines show in: people and drafts first, as in the design. */
export const LINE_ORDER: readonly NeedGroup[] = ["people", "drafts", "replies", "handoffs", "notices"];

const LABELS: Record<NeedGroup, [string, string]> = {
  people: ["person to approve", "people to approve"],
  drafts: ["message to approve", "messages to approve"],
  replies: ["reply to answer", "replies to answer"],
  handoffs: ["person handed to you", "people handed to you"],
  notices: ["quick check", "quick checks"],
};

const TABS: Record<NeedGroup, Tab> = {
  people: "people",
  drafts: "messages",
  replies: "replies",
  handoffs: "handoffs",
  notices: "checks",
};

export function lineLabel(key: NeedGroup, count: number): string {
  const [one, many] = LABELS[key];
  return count === 1 ? one : many;
}

/** Where a line's Open goes: Needs you on that line's tab. */
export function needsHref(tab: Tab): string {
  return tab === "all" ? "/needs" : `/needs?tab=${tab}`;
}

function isGroup(value: unknown): value is NeedGroup {
  return typeof value === "string" && (LINE_ORDER as readonly string[]).includes(value);
}

function isLine(value: unknown): value is NeedLineData {
  if (!value || typeof value !== "object") return false;
  const v = value as Record<string, unknown>;
  return isGroup(v.key) && typeof v.count === "number" && typeof v.line === "string";
}

/** The card's data when it has the API's shape, otherwise null. */
export function asNeedsCard(data: unknown): NeedsCardData | null {
  if (!data || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  if (typeof d.total !== "number" || !Array.isArray(d.groups) || !d.groups.every(isLine)) return null;
  return data as NeedsCardData;
}

/** The lines worth showing (groups with something in them), in the design's order. */
export function toNeedsData(card: NeedsCardData): NeedsData {
  const byKey = new Map(card.groups.map((g) => [g.key, g]));
  const lines = LINE_ORDER.flatMap((key): NeedLine[] => {
    const group = byKey.get(key);
    if (!group || group.count <= 0) return [];
    return [{ key, count: group.count, label: lineLabel(key, group.count), detail: group.line, tab: TABS[key] }];
  });
  return { total: card.total, lines };
}

/** "3 items", "1 item", or "Nothing waiting". */
export function itemsLabel(total: number): string {
  if (total <= 0) return "Nothing waiting";
  return `${total} item${total === 1 ? "" : "s"}`;
}
