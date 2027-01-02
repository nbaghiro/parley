/* The signed-in frame: the sidebar beside one main column (d2-parley-focus.html). On a phone the
   sidebar becomes a drawer opened from the top bar. The candidate sheet opens over any page from
   `?candidate=<id>`. */

import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { CandidateSheet } from "@/app/CandidateSheet";
import { CommandPalette } from "@/app/CommandPalette";
import { GmailReturn } from "@/app/GmailReturn";
import { billingNote } from "@/lib/api/billing";
import { refreshWhenShown } from "@/lib/cards";
import { isPlainKey, isTypingTarget } from "@/lib/keys";
import { readFlag, writeFlag } from "@/lib/storage";
import { navigate, type Route } from "@/lib/router";
import { needsOf, useSearches } from "@/lib/searches";
import { useMe } from "@/lib/session";
import { ShellContext } from "@/lib/shell";
import { Link } from "@/ui/Link";
import { Sidebar } from "@/ui/Sidebar";
import { cx } from "@/ui/cx";

const COLLAPSED_KEY = "parley.sidebar.collapsed";

export function Shell({ route, children }: { route: Route; children: ReactNode }) {
    const me = useMe();
    const searches = useSearches();
    const [collapsed, setCollapsed] = useState(() => readFlag(COLLAPSED_KEY));
    const [drawer, setDrawer] = useState(false);
    // ⌘K opens the command panel.
    const [command, setCommand] = useState(false);

    const toggle = useCallback(() => {
        setCollapsed((was) => {
            writeFlag(COLLAPSED_KEY, !was);
            return !was;
        });
    }, []);

    useEffect(() => refreshWhenShown(), []);

    // ⌘K (Ctrl+K) toggles the command panel; N starts a new search from anywhere outside a text
    // field (product.md, Design system).
    useEffect(() => {
        function onKey(event: KeyboardEvent) {
            if (
                (event.metaKey || event.ctrlKey) &&
                !event.altKey &&
                event.key.toLowerCase() === "k"
            ) {
                event.preventDefault();
                setDrawer(false);
                setCommand((was) => !was);
                return;
            }
            if (isTypingTarget(event.target)) return;
            if (isPlainKey(event, "n")) {
                event.preventDefault();
                navigate("/new");
            } else if (event.key === "Escape") {
                setDrawer(false);
            }
        }
        window.addEventListener("keydown", onKey);
        return () => {
            window.removeEventListener("keydown", onKey);
        };
    }, []);

    const shell = useMemo(
        () => ({
            openMenu: () => {
                setDrawer(true);
            },
        }),
        [],
    );
    const note = billingNote(me.user.billing);
    const ended = me.user.billing.plan === "ended";
    const current = { name: route.name, id: route.name === "search" ? route.id : undefined };
    const sidebar = (mobile: boolean) => (
        <Sidebar
            current={current}
            collapsed={mobile ? false : collapsed}
            onToggle={toggle}
            searches={searches.searches}
            searchesStatus={searches.status}
            needs={needsOf(searches)}
            paused={Boolean(me.user.paused_at)}
            user={{ name: me.user.name, email: me.user.email, image: me.user.image }}
            onNavigate={
                mobile
                    ? () => {
                          setDrawer(false);
                      }
                    : undefined
            }
        />
    );

    return (
        <ShellContext.Provider value={shell}>
            <div
                className={cx(
                    "grid h-screen overflow-hidden max-md:grid-cols-[minmax(0,1fr)]",
                    collapsed
                        ? "grid-cols-[60px_minmax(0,1fr)]"
                        : "grid-cols-[232px_minmax(0,1fr)]",
                )}
            >
                <div className="max-md:hidden">{sidebar(false)}</div>
                <main className="relative flex min-w-0 flex-col overflow-hidden bg-bg">
                    <GmailReturn skip={route.name === "settings" || route.name === "rules"} />
                    {note && route.name !== "settings" ? (
                        <p
                            role={ended ? "alert" : "status"}
                            data-testid="billing-note"
                            className={cx(
                                "m-0 flex-none border-b px-6 py-2 text-[13px] max-sm:px-4",
                                ended
                                    ? "border-bad/30 bg-bad/10 text-bad"
                                    : "border-line bg-hl text-hl-ink",
                            )}
                        >
                            {note}{" "}
                            <Link to="/settings#billing" className="font-medium underline">
                                {ended ? "Choose a plan in Settings" : "Choose a plan"}
                            </Link>
                            .
                        </p>
                    ) : null}
                    {me.user.paused_at &&
                    !ended &&
                    (route.name === "today" || route.name === "needs") ? (
                        <p
                            role="status"
                            data-testid="paused-note"
                            className="m-0 flex-none border-b border-line bg-hl px-6 py-2 text-[13px] text-hl-ink max-sm:px-4"
                        >
                            Everything is paused, so nothing sends. Resume it on{" "}
                            <Link to="/rules" className="font-medium underline">
                                Ground rules
                            </Link>
                            .
                        </p>
                    ) : null}
                    {children}
                </main>
            </div>
            <CandidateSheet />
            <CommandPalette
                open={command}
                onClose={() => {
                    setCommand(false);
                }}
            />
            {drawer ? (
                <div className="fixed inset-0 z-40 md:hidden">
                    <button
                        type="button"
                        aria-label="Close menu"
                        className="absolute inset-0 cursor-default border-0 bg-[rgba(20,20,18,.28)]"
                        onClick={() => {
                            setDrawer(false);
                        }}
                    />
                    <div className="absolute inset-y-0 left-0 w-[260px] max-w-[85vw] shadow-pop">
                        {sidebar(true)}
                    </div>
                </div>
            ) : null}
        </ShellContext.Provider>
    );
}
