/* Card data, shared by every place a card appears (product.md, Cards: the same card shows in the
   thread, on Today, on Needs you and in the sheet). Each ref is fetched once through GET
   /api/cards, batched across the cards that mount together, and an action's refreshed card replaces
   it everywhere at once. Cards are kept by key (`plan:search:0193...`). */

import { useCallback, useEffect, useSyncExternalStore } from "react";

import { act as postAct, getCards, type CardOut } from "@/lib/api/conversation";
import { errorCode } from "@/lib/api/http";

type CardState =
    | { status: "loading" }
    | { status: "ready"; card: CardOut }
    | { status: "missing"; message?: string }
    | { status: "failed"; error: unknown };

type Loader = (keys: readonly string[]) => Promise<CardOut[]>;
type Actor = (verb: string, key: string, args: Record<string, unknown>) => Promise<CardOut>;

/** A card the API says can't be shown because its row is gone (`unavailable`, `not_found`) is
    missing. One whose type the API hasn't built (`unsupported`) stays ready, so the registry
    shows it as a link. */
function stateOf(card: CardOut): CardState {
    if (card.type === "unavailable" && card.reason === "not_found")
        return { status: "missing", message: card.message };
    return { status: "ready", card };
}

const LOADING: CardState = { status: "loading" };

/** The most refs GET /api/cards takes in one call (`MAX_REFS` in api/app/routes/cards.py). */
const BATCH = 50;

export class CardStore {
    private states = new Map<string, CardState>();
    private listeners = new Set<() => void>();
    private queued = new Set<string>();
    private timer: ReturnType<typeof setTimeout> | null = null;
    /** Bumped by reset, so a batch that started before it doesn't write into the new store. */
    private epoch = 0;
    /** Bumped per key each time an action's card lands, so a read that was already on its way
      (and may have been answered before the action) doesn't overwrite the newer card. */
    private versions = new Map<string, number>();
    /** How many mounted cards show each key. A refresh reloads only these; the rest are marked
      stale and load again when they next mount. */
    private shown = new Map<string, number>();
    private stale = new Set<string>();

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
        this.listeners.forEach((l) => {
            l();
        });
    }

    /** Count a mounted card showing `key` until the returned cleanup runs. */
    show(key: string): () => void {
        this.shown.set(key, (this.shown.get(key) ?? 0) + 1);
        return () => {
            const left = (this.shown.get(key) ?? 1) - 1;
            if (left > 0) this.shown.set(key, left);
            else this.shown.delete(key);
        };
    }

    /** Ask for a ref. Already loaded or loading refs are left alone unless `force` is set or a
      refresh marked them stale while they were off screen. */
    request(ref: string, force = false): void {
        const current = this.states.get(ref);
        if (!force && current && current.status !== "failed" && !this.stale.has(ref)) return;
        this.stale.delete(ref);
        if (current?.status !== "ready") this.set(ref, LOADING);
        this.queued.add(ref);
        this.timer ??= setTimeout(() => {
            this.flush().catch(() => undefined);
        }, 0);
    }

    /** Load everything queued, in as few requests as the API's limit allows. */
    async flush(): Promise<void> {
        if (this.timer) clearTimeout(this.timer);
        this.timer = null;
        const refs = [...this.queued];
        this.queued.clear();
        const batches = [];
        for (let i = 0; i < refs.length; i += BATCH) batches.push(refs.slice(i, i + BATCH));
        await Promise.all(batches.map((batch) => this.loadBatch(batch)));
    }

    private async loadBatch(refs: readonly string[]): Promise<void> {
        const epoch = this.epoch;
        const asked = new Map(refs.map((ref) => [ref, this.version(ref)]));
        const unchanged = (ref: string) =>
            epoch === this.epoch && asked.get(ref) === this.version(ref);
        try {
            const cards = await this.load(refs);
            const byKey = new Map(cards.map((c) => [c.key, c]));
            for (const ref of refs) {
                if (!unchanged(ref)) continue;
                const card = byKey.get(ref);
                this.set(ref, card ? stateOf(card) : { status: "missing" });
            }
        } catch (error) {
            for (const ref of refs) {
                // A card already on screen keeps showing; only a first load shows the failure.
                if (unchanged(ref) && this.states.get(ref)?.status !== "ready")
                    this.set(ref, { status: "failed", error });
            }
        }
    }

    private version(key: string): number {
        return this.versions.get(key) ?? 0;
    }

    private land(key: string, card: CardOut): void {
        this.versions.set(key, this.version(key) + 1);
        this.stale.delete(key);
        this.set(key, stateOf(card));
    }

    /** Run an action and put the refreshed card in place. Rejects with the API's error. An
      action refused because another tab or Parley got there first (`changed`, or
      `action_refused` for one the card's state no longer allows) reads the card again, so the
      latest state shows. */
    async act(key: string, verb: string, args: Record<string, unknown> = {}): Promise<CardOut> {
        let card: CardOut;
        try {
            card = await this.actor(verb, key, args);
        } catch (error) {
            const code = errorCode(error);
            if (code === "changed" || code === "action_refused") this.request(key, true);
            throw error;
        }
        this.land(key, card);
        return card;
    }

    /** Put a card in place without a request, when its data came with something else. */
    put(card: CardOut): void {
        this.land(card.key, card);
    }

    /** Reload the mounted cards that `match` picks, after something outside a card changed
      them. Picked cards that aren't on screen load again when they next mount. */
    refresh(match: (key: string) => boolean = () => true): void {
        for (const key of this.states.keys()) {
            if (!match(key)) continue;
            if (this.shown.has(key)) this.request(key, true);
            else this.stale.add(key);
        }
    }

    reset(): void {
        this.epoch++;
        this.states.clear();
        this.versions.clear();
        this.stale.clear();
        this.queued.clear();
        if (this.timer) clearTimeout(this.timer);
        this.timer = null;
        this.listeners.forEach((l) => {
            l();
        });
    }
}

/** The store the app uses. Sign-out resets it. */
export const cardStore = new CardStore();

/** Reload the cards on screen when the tab comes back to the front, so a change made
    in another tab shows before the recruiter edits on top of it. Returns the cleanup. */
export function refreshWhenShown(store: CardStore = cardStore): () => void {
    const shown = () => {
        if (document.visibilityState !== "hidden") store.refresh();
    };
    window.addEventListener("focus", shown);
    document.addEventListener("visibilitychange", shown);
    return () => {
        window.removeEventListener("focus", shown);
        document.removeEventListener("visibilitychange", shown);
    };
}

export function useCard(
    key: string,
    store: CardStore = cardStore,
): {
    state: CardState;
    retry: () => void;
    act: (verb: string, args?: Record<string, unknown>) => Promise<CardOut>;
} {
    const state = useSyncExternalStore(
        store.subscribe,
        () => store.get(key),
        () => store.get(key),
    );
    useEffect(() => {
        store.request(key);
        return store.show(key);
    }, [store, key]);
    const retry = useCallback(() => {
        store.request(key, true);
    }, [store, key]);
    const run = useCallback(
        (verb: string, args: Record<string, unknown> = {}) => store.act(key, verb, args),
        [store, key],
    );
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
export function changedByReply(
    key: string,
    searchId: string,
    shown: readonly { type: string; ref: string }[],
): boolean {
    if (cardShowsSearch(key, searchId)) return true;
    return shown.some((card) => key === `${card.type}:${card.ref}` || relatedTo(card.type, key));
}

/** Whether an action on a card of `type` can change the card at `key`. Approving or skipping
    someone changes the people cards that list them, their person card, and the counts on the
    needs and stats cards. A draft that's approved, discarded or marked sent changes the needs
    and stats counts, and marking a LinkedIn note sent moves the person to contacted. Acting on
    a reply (sending the answer, taking over, not now) changes the person's stage, the answer's
    draft card, and the counts. Answering a suggestion or fixing a connection changes the needs
    card, and an accepted suggestion can change the plan. Resuming the people a lifted exclusion
    stopped changes their person and people cards and the counts. */
export function relatedTo(type: string, key: string): boolean {
    const other = key.slice(0, key.indexOf(":"));
    if (type === "connection") return other === "needs";
    if (type === "proposal") return other === "needs" || other === "plan" || other === "people";
    if (type === "resume") return other === "needs" || other === "people" || other === "person";
    if (type !== "people" && type !== "person" && type !== "draft" && type !== "reply")
        return false;
    if (other === "people" || other === "person" || other === "needs" || other === "stats")
        return true;
    // A draft and the reply it answers show the same message.
    return (type === "reply" && other === "draft") || (type === "draft" && other === "reply");
}
