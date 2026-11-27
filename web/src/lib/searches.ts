/* The sidebar's search list, shared with Today so both show the same needs count. One fetch
   serves every component using the hook; `reloadSearches()` refreshes it after a change. */

import { useEffect, useSyncExternalStore } from "react";

import { listSearches, type SearchSummary } from "@/lib/api/endpoints";

export type SearchesState =
  | { status: "loading"; searches: SearchSummary[] }
  | { status: "ready"; searches: SearchSummary[] }
  | { status: "failed"; searches: SearchSummary[] };

let state: SearchesState = { status: "loading", searches: [] };
let inflight: Promise<void> | null = null;
let loaded = false;
const listeners = new Set<() => void>();

function set(next: SearchesState): void {
  state = next;
  listeners.forEach((l) => l());
}

export function reloadSearches(load: () => Promise<SearchSummary[]> = listSearches): Promise<void> {
  loaded = true;
  inflight ??= load()
    .then((searches) => set({ status: "ready", searches }))
    .catch(() => set({ status: "failed", searches: state.searches }))
    .finally(() => {
      inflight = null;
    });
  return inflight;
}

/** Test hook and sign-out: forget the list so the next recruiter starts clean. */
export function resetSearches(): void {
  state = { status: "loading", searches: [] };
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
    if (!loaded) void reloadSearches();
  }, []);
  return current;
}
