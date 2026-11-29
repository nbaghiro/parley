/* Needs you (plan 4.3, 6; M5): everything waiting on the recruiter across searches, from
   `GET /api/needs`, as the cards the Needs you screen stacks for review.

   The API groups what's waiting (api/app/needs.py): replies (reply cards), proposed people
   (person cards), draft messages (draft cards), people handed to the recruiter (person cards)
   and unresolved notices. Each item is a card reference, `{type, ref, key}`, with the card's
   data and the search it belongs to:

     {total, groups: [{key, label, count, items: [{key, type, ref, search_id, search_title, data}]}]}

   The reader also accepts an object of arrays (`{replies: [...], people: [...]}`) or a bare
   list, since the route was written while the API side was being built.

   and sorts every item into one of the review tabs. */

import { cardKey, request, toCard, type CardOut } from "@/lib/api/conversation";

export type NeedKind = "replies" | "people" | "messages" | "handoffs" | "checks";

export type NeedItem = {
  /** The card key (`draft:message:0193...`), unique on the screen. */
  key: string;
  type: string;
  ref: string;
  kind: NeedKind;
  searchId: string | null;
  searchTitle: string;
  /** The card's data when the API sent it along, so the screen needn't fetch it again. */
  card: CardOut | null;
};

export type Needs = {
  items: NeedItem[];
  /** How many of each kind are waiting. People count by person, not by card. */
  counts: Record<NeedKind, number>;
  total: number;
};

export const KINDS: readonly NeedKind[] = ["replies", "people", "messages", "handoffs", "checks"];

export const KIND_LABELS: Record<NeedKind, string> = {
  replies: "Replies",
  people: "People",
  messages: "Messages",
  handoffs: "Handed to you",
  checks: "Checks",
};

const GROUP_KINDS: Record<string, NeedKind> = {
  people: "people",
  proposed: "people",
  candidates: "people",
  drafts: "messages",
  draft: "messages",
  messages: "messages",
  replies: "replies",
  reply: "replies",
  handoffs: "handoffs",
  handed_off: "handoffs",
  hand_offs: "handoffs",
  checks: "checks",
  notices: "checks",
  notice: "checks",
  changes: "checks",
};

const TYPE_KINDS: Record<string, NeedKind> = {
  people: "people",
  person: "people",
  draft: "messages",
  reply: "replies",
  notice: "checks",
};

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function kindOf(group: string, type: string): NeedKind {
  return GROUP_KINDS[group.toLowerCase()] ?? TYPE_KINDS[type] ?? "checks";
}

/** The search a card ref names (`search:<id>` or `search:<id>:proposed`), if any. */
function searchOfRef(ref: string): string | null {
  const [kind, id] = ref.split(":");
  return kind === "search" && id ? id : null;
}

function toItem(raw: unknown, group: string): NeedItem | null {
  if (!isObject(raw)) return null;
  const inner = isObject(raw.card) ? raw.card : raw;
  let type = str(inner.type);
  let ref = str(inner.ref);
  const key = str(inner.key);
  if ((!type || !ref) && key.includes(":")) {
    type ||= key.slice(0, key.indexOf(":"));
    ref ||= key.slice(key.indexOf(":") + 1);
  }
  if (!type || !ref) return null;
  const data = inner.data;
  const card = isObject(data) && Object.keys(data).length > 0 ? toCard({ type, ref, key: key || cardKey(type, ref), data }) : null;
  const d = isObject(data) ? data : {};
  const searchId = str(raw.search_id) || str(inner.search_id) || str(d.search_id) || searchOfRef(ref) || null;
  return {
    key: key || cardKey(type, ref),
    type,
    ref,
    kind: kindOf(group || str(raw.group) || str(raw.kind), type),
    searchId,
    searchTitle: str(raw.search_title) || str(inner.search_title) || str(d.search_title),
    card,
  };
}

/** How many people a people card stands for, when it says. */
function peopleIn(item: NeedItem): number {
  const d = item.card && isObject(item.card.data) ? item.card.data : null;
  if (!d) return 1;
  if (typeof d.total === "number") return d.total;
  return Array.isArray(d.rows) ? d.rows.length : 1;
}

export function toNeeds(body: unknown): Needs {
  const items: NeedItem[] = [];
  const declared: Partial<Record<NeedKind, number>> = {};
  const add = (raw: unknown, group: string) => {
    const item = toItem(raw, group);
    if (item && !items.some((i) => i.key === item.key)) items.push(item);
  };

  if (Array.isArray(body)) {
    body.forEach((raw) => add(raw, ""));
  } else if (isObject(body)) {
    const groups = body.groups;
    if (Array.isArray(groups)) {
      for (const g of groups) {
        if (!isObject(g)) continue;
        const name = str(g.key) || str(g.kind) || str(g.id) || str(g.name);
        const list = Array.isArray(g.items) ? g.items : Array.isArray(g.cards) ? g.cards : [];
        list.forEach((raw) => add(raw, name));
        if (typeof g.count === "number") {
          const kind = kindOf(name, "");
          declared[kind] = (declared[kind] ?? 0) + g.count;
        }
      }
    } else {
      const source = isObject(groups) ? groups : body;
      for (const [name, value] of Object.entries(source)) {
        if (Array.isArray(value)) value.forEach((raw) => add(raw, name));
        else if (isObject(value) && Array.isArray(value.items)) {
          value.items.forEach((raw) => add(raw, name));
          if (typeof value.count === "number") {
            const kind = kindOf(name, "");
            declared[kind] = (declared[kind] ?? 0) + value.count;
          }
        }
      }
    }
  }

  const counts = Object.fromEntries(KINDS.map((k) => [k, 0])) as Record<NeedKind, number>;
  for (const item of items) counts[item.kind] += item.kind === "people" ? peopleIn(item) : 1;
  for (const kind of KINDS) if (declared[kind] !== undefined) counts[kind] = declared[kind]!;
  const totalRaw = isObject(body) ? body.total : undefined;
  const total = typeof totalRaw === "number" ? totalRaw : KINDS.reduce((sum, k) => sum + counts[k], 0);
  return { items: sortItems(items), counts, total };
}

const ORDER: Record<NeedKind, number> = { replies: 0, people: 1, messages: 2, handoffs: 3, checks: 4 };

/** Replies first, since someone is waiting on an answer, then people, messages, hand-offs and
    checks, each in the order the API sent them. */
export function sortItems(items: readonly NeedItem[]): NeedItem[] {
  return items
    .map((item, i) => ({ item, i }))
    .sort((a, b) => ORDER[a.item.kind] - ORDER[b.item.kind] || a.i - b.i)
    .map(({ item }) => item);
}

export async function getNeeds(signal?: AbortSignal): Promise<Needs> {
  return toNeeds(await request<unknown>("GET", "/api/needs", { signal }));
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
