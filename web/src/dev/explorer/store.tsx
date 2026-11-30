/* The full-app playground's shared state: which waiting items have been dealt with, so approving
   something on Today, in Needs you or in a search updates the counts everywhere. */

import { useCallback, useMemo, useState, type ReactNode } from "react";

import { DemoStore } from "./storeContext";

export function DemoStoreProvider({ children }: { children: ReactNode }) {
  const [done, setDone] = useState<ReadonlySet<string>>(new Set());
  const markDone = useCallback((item: string) => setDone((d) => new Set(d).add(item)), []);
  const reset = useCallback(() => setDone(new Set()), []);
  const value = useMemo(() => ({ done, markDone, reset }), [done, markDone, reset]);
  return <DemoStore.Provider value={value}>{children}</DemoStore.Provider>;
}
