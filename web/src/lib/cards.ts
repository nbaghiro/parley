/* Card data, shared by every place a card appears (plan 5: the same card shows in the thread,
   on Today, on Needs you and in the sheet). Each ref is fetched once through GET /api/cards,
   batched across the cards that mount together, and an action's refreshed card replaces it
   everywhere at once. Cards are kept by key (`plan:search:0193...`). */

import { useCallback, useEffect, useSyncExternalStore } from "react";

import { act as postAct, getCards, type CardOut } from "@/lib/api/conversation";

export type CardState =
  | { status: "loading" }
  | { status: "ready"; card: CardOut }
  | { status: "missing"; message?: string }
  | { status: "failed"; error: unknown };

type Loader = (keys: readonly string[]) => Promise<CardOut[]>;
type Actor = (verb: string, key: string, args: Record<string, unknown>) => Promise<CardOut>;

/** A card the API says can't be shown because its row is gone (`unavailable`, `not_found`).
    One whose type the API hasn't built stays a card marked `unsupported`, so the registry shows
    it as a link even when the web has a component for that type. */
function stateOf(card: CardOut): CardState {
  if (card.type !== "unavailable") return { status: "ready", card };
  const data = (card.data ?? {}) as { reason?: unknown; message?: unknown; card_type?: unknown };
  if (data.reason === "unsupported" && typeof data.card_type === "string") {
    return { status: "ready", card: { ...card, type: data.card_type, data: { unsupported: true } } };
  }
  return { status: "missing", message: typeof data.message === "string" ? data.message : undefined };
}

const LOADING: CardState = { status: "loading" };

export class CardStore {
  private states = new Map<string, CardState>();
  private listeners = new Set<() => void>();
  private queued = new Set<string>();
  private timer: ReturnType<typeof setTimeout> | null = null;
  /** Bumped by reset, so a batch that started before it doesn't write into the new store. */
  private epoch = 0;

  constructor(
    private load: Loader = getCards,
    private actor: Actor = postAct,
  ) {}

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  get(ref: string): CardState {
    return this.states.get(ref) ?? LOADING;
  }

  private set(ref: string, state: CardState): void {
    this.states.set(ref, state);
    this.listeners.forEach((l) => l());
  }

  /** Ask for a ref. Already loaded or loading refs are left alone unless `force` is set. */
  request(ref: string, force = false): void {
    const current = this.states.get(ref);
    if (!force && current && current.status !== "failed") return;
    if (current?.status !== "ready") this.set(ref, LOADING);
    this.queued.add(ref);
    this.timer ??= setTimeout(() => {
      this.flush().catch(() => undefined);
    }, 0);
  }

  /** Load everything queued in one request. */
  async flush(): Promise<void> {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    const refs = [...this.queued];
    this.queued.clear();
    if (refs.length === 0) return;
    const epoch = this.epoch;
    try {
      const cards = await this.load(refs);
      if (epoch !== this.epoch) return;
      const byKey = new Map(cards.map((c) => [c.key, c]));
      for (const ref of refs) {
        const card = byKey.get(ref);
        this.set(ref, card ? stateOf(card) : { status: "missing" });
      }
    } catch (error) {
      if (epoch !== this.epoch) return;
      for (const ref of refs) {
        // A card already on screen keeps showing; only a first load shows the failure.
        if (this.states.get(ref)?.status !== "ready") this.set(ref, { status: "failed", error });
      }
    }
  }

  /** Run an action and put the refreshed card in place. Rejects with the API's error. */
  async act(key: string, verb: string, args: Record<string, unknown> = {}): Promise<CardOut> {
    const card = await this.actor(verb, key, args);
    this.set(key, stateOf(card));
    return card;
  }

  /** Put a card in place without a request, for tests. */
  put(card: CardOut): void {
    this.set(card.key, stateOf(card));
  }

  /** Reload every card this store holds that `match` picks, after something outside a card
      changed them. */
  refresh(match: (key: string) => boolean = () => true): void {
    for (const key of this.states.keys()) if (match(key)) this.request(key, true);
  }

  reset(): void {
    this.epoch++;
    this.states.clear();
    this.queued.clear();
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.listeners.forEach((l) => l());
  }
}

/** The store the app uses. Sign-out resets it. */
export const cardStore = new CardStore();

export function useCard(key: string, store: CardStore = cardStore): { state: CardState; retry: () => void; act: (verb: string, args?: Record<string, unknown>) => Promise<CardOut> } {
  const state = useSyncExternalStore(
    store.subscribe,
    () => store.get(key),
    () => store.get(key),
  );
  useEffect(() => {
    store.request(key);
  }, [store, key]);
  const retry = useCallback(() => store.request(key, true), [store, key]);
  const run = useCallback((verb: string, args: Record<string, unknown> = {}) => store.act(key, verb, args), [store, key]);
  return { state, retry, act: run };
}

/** Whether a card key (`plan:search:<id>`, `people:search:<id>:proposed`) shows this search. */
export function cardShowsSearch(key: string, searchId: string): boolean {
  const ref = key.slice(key.indexOf(":") + 1);
  return ref === `search:${searchId}` || ref.startsWith(`search:${searchId}:`);
}

/** Whether a chat reply on search `searchId` that showed `shown` can have changed the card at
    `key`. Chat can change the brief (every card about the search), and a card the reply shows
    may be one already on screen that the run just changed: the Writer rewriting an answer
    shows the reply card the thread already holds. Those, and what an action on them would
    change, read again. */
export function changedByReply(key: string, searchId: string, shown: readonly { type: string; ref: string }[]): boolean {
  if (cardShowsSearch(key, searchId)) return true;
  return shown.some((card) => key === `${card.type}:${card.ref}` || relatedTo(card.type, key));
}

/** Whether an action on a card of `type` can change the card at `key`. Approving or skipping
    someone changes the people cards that list them, their person card, and the counts on the
    needs and stats cards. A draft that's approved, discarded or marked sent changes the needs
    and stats counts, and marking a LinkedIn note sent moves the person to contacted. Acting on
    a reply (sending the answer, taking over, not now) changes the person's stage, the answer's
    draft card, and the counts. Answering a suggestion or fixing a connection changes the needs
    card, and an accepted suggestion can change the plan. */
export function relatedTo(type: string, key: string): boolean {
  const other = key.slice(0, key.indexOf(":"));
  if (type === "connection") return other === "needs";
  if (type === "proposal") return other === "needs" || other === "plan" || other === "people";
  if (type !== "people" && type !== "person" && type !== "draft" && type !== "reply") return false;
  if (other === "people" || other === "person" || other === "needs" || other === "stats") return true;
  // A draft and the reply it answers show the same message.
  return (type === "reply" && other === "draft") || (type === "draft" && other === "reply");
}
