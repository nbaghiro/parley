/* The signed-in frame: the sidebar beside one main column (d2-parley-focus.html). On a phone the
   sidebar becomes a drawer opened from the top bar. The candidate sheet opens over any page from
   `?candidate=<id>`. */

import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { CandidateSheet } from "@/app/CandidateSheet";
import { GmailReturn } from "@/app/GmailReturn";
import { totalNeeds } from "@/lib/api/endpoints";
import { isPlainKey, isTypingTarget } from "@/lib/keys";
import { readFlag, writeFlag } from "@/lib/prefs";
import { navigate, type Route } from "@/lib/router";
import { useSearches } from "@/lib/searches";
import { useMe, useSession } from "@/lib/session";
import { ShellContext } from "@/lib/shell";
import { Sidebar } from "@/ui/Sidebar";
import { cx } from "@/ui/cx";

const COLLAPSED_KEY = "parley.sidebar.collapsed";

export function Shell({ route, children }: { route: Route; children: ReactNode }) {
  const me = useMe();
  const { signOut } = useSession();
  const searches = useSearches();
  const [collapsed, setCollapsed] = useState(() => readFlag(COLLAPSED_KEY));
  const [drawer, setDrawer] = useState(false);

  const toggle = useCallback(() => {
    setCollapsed((was) => {
      writeFlag(COLLAPSED_KEY, !was);
      return !was;
    });
  }, []);

  // N starts a new search from anywhere outside a text field (plan 3.3).
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (isTypingTarget(event.target)) return;
      if (isPlainKey(event, "n")) {
        event.preventDefault();
        navigate("/new");
      } else if (event.key === "Escape") {
        setDrawer(false);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const shell = useMemo(() => ({ openMenu: () => setDrawer(true) }), []);
  const current = { name: route.name, id: route.name === "search" ? route.id : undefined };
  const sidebar = (mobile: boolean) => (
    <Sidebar
      current={current}
      collapsed={mobile ? false : collapsed}
      onToggle={toggle}
      searches={searches.searches}
      searchesStatus={searches.status}
      needs={totalNeeds(searches.searches)}
      user={{ name: me.user.name, email: me.user.email }}
      onSignOut={() => void signOut()}
      onNavigate={mobile ? () => setDrawer(false) : undefined}
    />
  );

  return (
    <ShellContext.Provider value={shell}>
      <div
        className={cx(
          "grid h-screen overflow-hidden max-md:grid-cols-[minmax(0,1fr)]",
          collapsed ? "grid-cols-[60px_minmax(0,1fr)]" : "grid-cols-[232px_minmax(0,1fr)]",
        )}
      >
        <div className="max-md:hidden">{sidebar(false)}</div>
        <main className="relative flex min-w-0 flex-col overflow-hidden bg-bg">
          <GmailReturn skip={route.name === "settings"} />
          {children}
        </main>
      </div>
      <CandidateSheet />
      {drawer ? (
        <div className="fixed inset-0 z-40 md:hidden">
          <button
            type="button"
            aria-label="Close menu"
            className="absolute inset-0 cursor-default border-0 bg-[rgba(20,20,18,.28)]"
            onClick={() => setDrawer(false)}
          />
          <div className="absolute inset-y-0 left-0 w-[260px] max-w-[85vw] shadow-pop">{sidebar(true)}</div>
        </div>
      ) : null}
    </ShellContext.Provider>
  );
}
