/* The sidebar's search list, shared with Today so both show the same needs count. One fetch
   serves every component using the hook; `reloadSearches()` refreshes it after a change.

   The Needs you total comes from GET /api/needs/count alongside the list. It counts what belongs
   to no search (a notice to reconnect Gmail), which summing each search's count would miss. Until
   it has loaded, or when it fails, `needsOf` falls back to that sum. */

import { useEffect, useSyncExternalStore } from "react";

import {
    countNeeds,
    listSearches,
    totalNeeds,
    type SearchStatus,
    type SearchSummary,
} from "@/lib/api/endpoints";

/** `needs` is the Needs you total from the API, or null while it isn't known. */
interface SearchesState {
    status: "loading" | "ready" | "failed";
    searches: SearchSummary[];
    needs: number | null;
}

const EMPTY: SearchesState = { status: "loading", searches: [], needs: null };

let state = EMPTY;
let inflight: Promise<void> | null = null;
let loaded = false;
/** Bumped by resetSearches, so a load that started for the previous recruiter is dropped. */
let epoch = 0;
const listeners = new Set<() => void>();

function set(next: SearchesState): void {
    state = next;
    listeners.forEach((l) => {
        l();
    });
}

export function reloadSearches(
    load: () => Promise<SearchSummary[]> = listSearches,
    count: () => Promise<number> = countNeeds,
): Promise<void> {
    loaded = true;
    if (inflight) return inflight;
    const started = epoch;
    const pending = Promise.all([load(), count().catch(() => null)])
        .then(([searches, needs]) => {
            if (started === epoch) set({ status: "ready", searches, needs });
        })
        .catch(() => {
            if (started === epoch)
                set({ status: "failed", searches: state.searches, needs: state.needs });
        })
        .finally(() => {
            if (inflight === pending) inflight = null;
        });
    inflight = pending;
    return pending;
}

/** The Needs you count the sidebar and Today show. */
export function needsOf(current: SearchesState): number {
    return current.needs ?? totalNeeds(current.searches);
}

/** Test hook and sign-out: forget the list so the next recruiter starts clean. */
export function resetSearches(): void {
    epoch++;
    inflight = null;
    loaded = false;
    set(EMPTY);
}

export function useSearches(): SearchesState {
    const current = useSyncExternalStore(
        (l) => {
            listeners.add(l);
            return () => listeners.delete(l);
        },
        () => state,
        () => state,
    );
    useEffect(() => {
        if (!loaded) reloadSearches().catch(() => undefined);
    }, []);
    return current;
}

/** A search's status in a word, as the top bar and the command panel show it. */
export const STATUS_WORD: Record<SearchStatus, string> = {
    draft: "Draft",
    running: "Live",
    paused: "Paused",
    closed: "Closed",
};
