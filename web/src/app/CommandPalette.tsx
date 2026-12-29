/* The command panel (⌘K, and the sidebar's Search button): one box to jump to a page,
   open a search, find a person across every search, or start a new search from what was typed.
   Pages and searches filter locally; people come from GET /api/people?q=, a moment after typing
   stops. Arrow keys move, Enter opens, Escape closes. */

import { Dialog } from "radix-ui";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { listPeople, type PeopleRow } from "@/lib/api/people";
import { openCandidate } from "@/lib/candidate";
import { startSearch } from "@/lib/pending";
import { navigate } from "@/lib/router";
import { STATUS_WORD, useSearches } from "@/lib/searches";
import { Icon, type IconName } from "@/ui/Icon";
import { cx } from "@/ui/cx";

interface Item {
    key: string;
    group: "Go to" | "Searches" | "People" | "Start";
    icon: ReactNode;
    label: string;
    hint?: string;
    run: () => void;
}

const PAGES: { to: string; label: string; icon: IconName; words: string }[] = [
    { to: "/new", label: "New search", icon: "plus", words: "new search role hire start" },
    { to: "/", label: "Today", icon: "home", words: "today home brief morning" },
    {
        to: "/needs",
        label: "Needs you",
        icon: "inbox",
        words: "needs you inbox approve drafts replies",
    },
    { to: "/people", label: "People", icon: "users", words: "people candidates everyone" },
    { to: "/activity", label: "Activity", icon: "clock", words: "activity log history" },
    {
        to: "/rules",
        label: "Ground rules",
        icon: "shield",
        words: "ground rules limits autonomy quiet hours",
    },
    {
        to: "/settings",
        label: "Settings",
        icon: "settings",
        words: "settings gmail account connections sign out",
    },
];

const has = (text: string, q: string) => text.toLowerCase().includes(q);

/** People matching the query, fetched a moment after typing stops. */
function usePeople(q: string): { rows: PeopleRow[]; loading: boolean } {
    const [state, setState] = useState<{ q: string; rows: PeopleRow[] }>({ q: "", rows: [] });
    const term = q.trim();
    useEffect(() => {
        if (term.length < 2) return;
        const ctrl = new AbortController();
        const timer = window.setTimeout(() => {
            listPeople({ q: term, limit: 6 }, ctrl.signal).then(
                (page) => {
                    setState({ q: term, rows: page.people });
                },
                () => {
                    setState({ q: term, rows: [] });
                },
            );
        }, 160);
        return () => {
            window.clearTimeout(timer);
            ctrl.abort();
        };
    }, [term]);
    if (term.length < 2) return { rows: [], loading: false };
    return { rows: state.q === term ? state.rows : [], loading: state.q !== term };
}

export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
    return (
        <Dialog.Root
            open={open}
            onOpenChange={(o) => {
                if (!o) onClose();
            }}
        >
            <Dialog.Portal>
                <Dialog.Overlay className="fixed inset-0 z-50 bg-[rgba(20,20,18,.28)]" />
                <Dialog.Content
                    aria-describedby={undefined}
                    className="fixed top-[14vh] left-1/2 z-50 flex max-h-[70vh] w-[min(640px,calc(100vw-24px))] -translate-x-1/2 flex-col overflow-hidden rounded-2xl border border-line bg-card text-ink shadow-pop outline-none"
                >
                    <Dialog.Title className="sr-only">Search Parley</Dialog.Title>
                    {open ? <Panel onClose={onClose} /> : null}
                </Dialog.Content>
            </Dialog.Portal>
        </Dialog.Root>
    );
}

function Panel({ onClose }: { onClose: () => void }) {
    const [q, setQ] = useState("");
    const [active, setActive] = useState(0);
    const { searches } = useSearches();
    const people = usePeople(q);
    const list = useRef<HTMLDivElement>(null);
    const term = q.trim().toLowerCase();

    const items = useMemo(() => {
        const go = (to: string) => () => {
            onClose();
            navigate(to);
        };
        const out: Item[] = [];
        for (const p of PAGES) {
            if (!term || has(p.label, term) || has(p.words, term)) {
                out.push({
                    key: `page:${p.to}`,
                    group: "Go to",
                    icon: <Icon name={p.icon} size={15} />,
                    label: p.label,
                    run: go(p.to),
                });
            }
        }
        for (const s of searches
            .filter((s) => !term || has(s.title, term))
            .slice(0, term ? 6 : 5)) {
            out.push({
                key: `search:${s.id}`,
                group: "Searches",
                icon: (
                    <span
                        className={cx(
                            "size-1.5 rounded-full",
                            s.status === "running" ? "bg-good" : "bg-line2",
                        )}
                    />
                ),
                label: s.title,
                hint: s.needs
                    ? `${STATUS_WORD[s.status]} · ${String(s.needs)} waiting`
                    : STATUS_WORD[s.status],
                run: go(`/searches/${encodeURIComponent(s.id)}`),
            });
        }
        for (const p of people.rows) {
            out.push({
                key: `person:${p.candidate_id}`,
                group: "People",
                icon: <Icon name="user" size={15} />,
                label: p.name,
                hint: [
                    p.title && p.company ? `${p.title} at ${p.company}` : p.title || p.company,
                    p.search_title,
                ]
                    .filter(Boolean)
                    .join(" · "),
                run: () => {
                    onClose();
                    openCandidate(p.candidate_id);
                },
            });
        }
        if (q.trim().length >= 3) {
            out.push({
                key: "start",
                group: "Start",
                icon: <Icon name="sparkle" size={15} />,
                label: `Start a new search: “${q.trim()}”`,
                run: () => {
                    onClose();
                    startSearch({ body: q.trim(), files: [] }).catch(() => {
                        navigate("/new");
                    });
                },
            });
        }
        return out;
    }, [term, q, searches, people.rows, onClose]);

    const index = Math.min(active, Math.max(items.length - 1, 0));

    useEffect(() => {
        list.current
            ?.querySelector(`[data-index="${String(index)}"]`)
            ?.scrollIntoView({ block: "nearest" });
    }, [index]);

    function onKey(e: React.KeyboardEvent) {
        if (e.key === "ArrowDown") {
            e.preventDefault();
            setActive((index + 1) % Math.max(items.length, 1));
        } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((index - 1 + items.length) % Math.max(items.length, 1));
        } else if (e.key === "Enter" && !e.nativeEvent.isComposing) {
            e.preventDefault();
            items[index]?.run();
        }
    }

    let last = "";
    return (
        <>
            <label className="flex flex-none items-center gap-2.5 border-b border-line px-4">
                <span className="text-faint">
                    <Icon name="search" size={16} />
                </span>
                <input
                    autoFocus
                    value={q}
                    onChange={(e) => {
                        setQ(e.target.value);
                        setActive(0);
                    }}
                    onKeyDown={onKey}
                    placeholder="Search people and searches, or jump to a page"
                    aria-label="Search Parley"
                    aria-controls="cmdk-list"
                    aria-activedescendant={items[index] ? `cmdk-${String(index)}` : undefined}
                    className="h-[52px] min-w-0 flex-1 border-0 bg-transparent text-[15px] text-ink outline-none placeholder:text-faint"
                />
                <kbd className="rounded border border-line2 px-1.5 font-mono text-[11px] text-faint">
                    Esc
                </kbd>
            </label>
            <div
                ref={list}
                id="cmdk-list"
                role="listbox"
                aria-label="Results"
                className="min-h-0 flex-1 overflow-auto p-1.5"
            >
                {items.map((item, i) => {
                    const head = item.group !== last ? item.group : null;
                    last = item.group;
                    return (
                        <div key={item.key}>
                            {head && head !== "Start" ? (
                                <div className="px-2.5 pt-2.5 pb-1 text-xs text-faint">{head}</div>
                            ) : null}
                            <div
                                id={`cmdk-${String(i)}`}
                                data-index={i}
                                role="option"
                                aria-selected={i === index}
                                onMouseMove={() => {
                                    setActive(i);
                                }}
                                onClick={item.run}
                                className={cx(
                                    "flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2 text-[14px]",
                                    i === index ? "bg-soft2" : "",
                                    head === "Start" && "mt-1.5",
                                )}
                            >
                                <span className="inline-grid size-4 flex-none place-items-center text-mute">
                                    {item.icon}
                                </span>
                                <span className="min-w-0 truncate">{item.label}</span>
                                {item.hint ? (
                                    <span className="ml-auto max-w-[50%] min-w-0 truncate pl-3 text-[12.5px] text-faint">
                                        {item.hint}
                                    </span>
                                ) : null}
                            </div>
                        </div>
                    );
                })}
                {people.loading ? (
                    <p className="m-0 px-2.5 py-2 text-[12.5px] text-faint">Looking for people</p>
                ) : null}
                {!people.loading && items.length === 0 ? (
                    <p className="m-0 px-2.5 py-3 text-[13px] text-faint">
                        Nothing matches. Try a name, a company or a search title.
                    </p>
                ) : null}
            </div>
        </>
    );
}
