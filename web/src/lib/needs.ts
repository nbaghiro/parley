/* Needs you: every open decision across searches, and every connection that stopped working,
   from `GET /api/needs`, as the cards the Needs you screen stacks for review.

   The API groups them in order of urgency (app/decisions.py): hand-offs first, then replies with
   a drafted answer, messages to approve, people to review, Parley's suggestions, and failed
   connections. Each item names its card (`type`, `ref`, `key`), the decision behind it, its
   search, and the card's current data, so the screen needn't fetch it again:

     {total, groups: [{key, label, count, items: [{key, type, ref, decision_id, search_id, search_title, data}]}]} */

import { api, type Schema } from "@/lib/api/client";
import { toCard, type CardOut } from "@/lib/api/conversation";
import { unwrap } from "@/lib/api/http";

export type NeedKind = Schema<"NeedGroup">["key"];

export type NeedItem = {
  /** The card key (`draft:message:0193...`), unique on the screen. */
  key: string;
  type: string;
  ref: string;
  kind: NeedKind;
  /** The decision the card answers; null for a failed connection. */
  decisionId: string | null;
  searchId: string | null;
  searchTitle: string;
  /** The card's data as the API sent it, so the screen needn't fetch it again. */
  card: CardOut | null;
};

export type Needs = {
  items: NeedItem[];
  counts: Record<NeedKind, number>;
  total: number;
};

/** The order Needs you shows them in, most urgent first. */
export const KINDS: readonly NeedKind[] = ["handoffs", "replies", "drafts", "people", "proposals", "connections"];

export const KIND_LABELS: Record<NeedKind, string> = {
  handoffs: "Handed to you",
  replies: "Replies",
  drafts: "Messages",
  people: "People",
  proposals: "Suggestions",
  connections: "Connections",
};

export function toNeeds(body: Schema<"Needs">): Needs {
  const items: NeedItem[] = [];
  const counts = Object.fromEntries(KINDS.map((k) => [k, 0])) as Record<NeedKind, number>;
  for (const group of body.groups) {
    counts[group.key] = group.count;
    for (const raw of group.items) {
      if (items.some((i) => i.key === raw.key)) continue;
      const data = raw.data && typeof raw.data === "object" && Object.keys(raw.data).length > 0 ? raw.data : null;
      items.push({
        key: raw.key,
        type: raw.type,
        ref: raw.ref,
        kind: group.key,
        decisionId: raw.decision_id,
        searchId: raw.search_id,
        searchTitle: raw.search_title,
        card: data ? toCard({ type: raw.type, ref: raw.ref, key: raw.key, data }) : null,
      });
    }
  }
  return { items: sortItems(items), counts, total: body.total };
}

/** Most urgent first, each kind in the order the API sent it. */
export function sortItems(items: readonly NeedItem[]): NeedItem[] {
  return items
    .map((item, i) => ({ item, i }))
    .sort((a, b) => KINDS.indexOf(a.item.kind) - KINDS.indexOf(b.item.kind) || a.i - b.i)
    .map(({ item }) => item);
}

export async function getNeeds(signal?: AbortSignal): Promise<Needs> {
  return toNeeds(await unwrap(api.GET("/api/needs", { signal })));
}

/** The people waiting for approval that can be approved together, by decision. */
export function batchable(items: readonly NeedItem[], cleared: ReadonlySet<string>): NeedItem[] {
  return items.filter((i) => i.kind === "people" && i.decisionId && !cleared.has(i.key));
}

/* ---------- the review list ---------- */

/** The list after a reload: items already on screen keep their place (so focus doesn't jump
    while the recruiter works down the list), new ones join at the end, and the keys no longer
    waiting come back as cleared. */
export function mergeReview(current: readonly NeedItem[], next: readonly NeedItem[]): { items: NeedItem[]; cleared: Set<string> } {
  const nextKeys = new Set(next.map((i) => i.key));
  const known = new Set(current.map((i) => i.key));
  const cleared = new Set(current.filter((i) => !nextKeys.has(i.key)).map((i) => i.key));
  const fresh = new Map(next.map((i) => [i.key, i]));
  const items = [...current.map((i) => fresh.get(i.key) ?? i), ...next.filter((i) => !known.has(i.key))];
  return { items, cleared };
}

export type Tab = "all" | NeedKind;

/** The tab named in `?tab=` (the needs card's Open links there), or All. */
export function parseTab(value: string | null | undefined): Tab {
  return value && (KINDS as readonly string[]).includes(value) ? (value as NeedKind) : "all";
}

export function inTab(item: Pick<NeedItem, "kind">, tab: Tab): boolean {
  return tab === "all" || item.kind === tab;
}

/** The tabs worth showing: All, and every kind with something in it now or earlier this visit. */
export function visibleTabs(items: readonly Pick<NeedItem, "kind">[]): Tab[] {
  const present = new Set(items.map((i) => i.kind));
  return ["all", ...KINDS.filter((k) => present.has(k))];
}

/** "3 of 7 cleared". */
export function progressLabel(cleared: number, total: number): string {
  return `${cleared} of ${total} cleared`;
}

/** The index J (+1) or K (-1) moves to from `index` (-1 when nothing has focus yet), staying
    inside the list. */
export function step(index: number, length: number, by: 1 | -1): number {
  if (length === 0) return -1;
  if (index < 0) return by === 1 ? 0 : length - 1;
  return Math.max(0, Math.min(length - 1, index + by));
}

/** The next item still waiting after `index`, wrapping to the first one still waiting before
    it; -1 when everything is cleared. */
export function nextWaiting(keys: readonly string[], cleared: ReadonlySet<string>, index: number): number {
  for (let i = index + 1; i < keys.length; i++) if (!cleared.has(keys[i]!)) return i;
  for (let i = 0; i < Math.min(index, keys.length); i++) if (!cleared.has(keys[i]!)) return i;
  return -1;
}
