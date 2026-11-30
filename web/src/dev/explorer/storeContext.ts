/* The full-app playground's shared state and the hooks that read it (the provider is in store.tsx). */

import { createContext, useContext, useState } from "react";

import { WAITING } from "./demo";

export type Store = { done: ReadonlySet<string>; markDone: (item: string) => void; reset: () => void };

export const DemoStore = createContext<Store | null>(null);

/** One waiting item: whether it's dealt with, and how to mark it. Outside the full app it's local. */
export function useItem(item: string | undefined): [boolean, () => void] {
  const store = useContext(DemoStore);
  const [local, setLocal] = useState(false);
  if (!store || !item) return [local, () => setLocal(true)];
  return [store.done.has(item), () => store.markDone(item)];
}

/** What's still waiting, per search and in total. */
export function useWaiting() {
  const store = useContext(DemoStore);
  const open = WAITING.filter((w) => !store?.done.has(w.item));
  const bySearch = (id: string) => open.filter((w) => w.search === id).length;
  return { open, total: open.length, bySearch, reset: store?.reset ?? (() => undefined) };
}
