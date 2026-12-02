/* The sidebar's search list, shared with Today so both show the same needs count. One fetch
   serves every component using the hook; `reloadSearches()` refreshes it after a change.

   The Needs you total comes from GET /api/needs/count alongside the list. It counts what belongs
   to no search (a notice to reconnect Gmail), which summing each search's count would miss. Until
   it has loaded, or when it fails, `needsOf` falls back to that sum. */

import { useEffect, useSyncExternalStore } from "react";

import { countNeeds, listSearches, totalNeeds, type SearchSummary } from "@/lib/api/endpoints";

/** `needs` is the Needs you total from the API, or null while it isn't known. */
export type SearchesState =
  | { status: "loading"; searches: SearchSummary[]; needs: number | null }
  | { status: "ready"; searches: SearchSummary[]; needs: number | null }
  | { status: "failed"; searches: SearchSummary[]; needs: number | null };

let state: SearchesState = { status: "loading", searches: [], needs: null };
let inflight: Promise<void> | null = null;
let loaded = false;
const listeners = new Set<() => void>();

function set(next: SearchesState): void {
  state = next;
  listeners.forEach((l) => l());
}

export function reloadSearches(
  load: () => Promise<SearchSummary[]> = listSearches,
  count: () => Promise<number> = countNeeds,
): Promise<void> {
  loaded = true;
  inflight ??= Promise.all([load(), count().catch(() => null)])
    .then(([searches, needs]) => set({ status: "ready", searches, needs }))
    .catch(() => set({ status: "failed", searches: state.searches, needs: state.needs }))
    .finally(() => {
      inflight = null;
    });
  return inflight;
}

/** The Needs you count the sidebar and Today show. */
export function needsOf(current: SearchesState): number {
  return current.needs ?? totalNeeds(current.searches);
}

/** Test hook and sign-out: forget the list so the next recruiter starts clean. */
export function resetSearches(): void {
  state = { status: "loading", searches: [], needs: null };
  inflight = null;
  loaded = false;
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
