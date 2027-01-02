/* People by stage, from GET /api/people: everyone across searches on the People screen, or one
   search's people in its Pipeline view. Each row opens the person sheet. The stage tabs carry
   counts, a name filter narrows the list, and older people page in with Show more. Contacted and
   Handed off count the way Today does, so someone who replied is under Contacted too, and a
   hand-off waiting in Needs you is under Handed off. */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { STAGE_LABELS } from "@/cards/people";
import { describeError } from "@/lib/api/http";
import { listPeople, type PeoplePage, type PeopleRow } from "@/lib/api/people";
import { openCandidate } from "@/lib/candidate";
import { FILTER_LABELS, filterTabs, roleOf, rowStatus, type StageFilter } from "@/lib/peopleView";
import { Avatar } from "@/ui/Avatar";
import { Button } from "@/ui/Button";
import { EmptyRow } from "@/ui/EmptyState";
import { inputClass } from "@/ui/Field";
import { FitScore } from "@/ui/FitScore";
import { Icon } from "@/ui/Icon";
import { cx } from "@/ui/cx";

const PAGE = 50;
const POLL_MS = 20_000;

interface Ready {
    status: "ready";
    rows: PeopleRow[];
    /** Whether Show more has brought in older pages, which a poll of the first page keeps. */
    paged: boolean;
    tally: Tally;
    before: string | null;
    more: "idle" | "loading" | "failed";
}

type Tally = Pick<PeoplePage, "counts" | "everyone">;

const NO_TALLY: Tally = { counts: {}, everyone: 0 };

/** A new stage or name loads with the last counts kept, so the tabs don't drop to zero meanwhile. */
type State = { status: "loading"; tally: Tally } | { status: "failed"; error: unknown } | Ready;

function tallyOf(state: State): Tally {
    return state.status === "failed" ? NO_TALLY : state.tally;
}

function tallyOfPage(page: PeoplePage): Tally {
    return { counts: page.counts, everyone: page.everyone };
}

/** Rows come newest first, by when the person joined the search. */
function olderThan(row: PeopleRow, than: PeopleRow): boolean {
    return (
        row.created_at < than.created_at ||
        (row.created_at === than.created_at && row.candidate_id < than.candidate_id)
    );
}

/** A fresh first page in place of the old one, keeping the older pages already shown. */
function withFirstPage(state: State, page: PeoplePage): Ready {
    const last = page.people.at(-1);
    if (state.status !== "ready" || !state.paged || !last || page.before === null) {
        return {
            status: "ready",
            rows: page.people,
            paged: false,
            tally: tallyOfPage(page),
            before: page.before,
            more: "idle",
        };
    }
    const fresh = new Set(page.people.map((r) => r.candidate_id));
    const older = state.rows.filter((r) => !fresh.has(r.candidate_id) && olderThan(r, last));
    return { ...state, rows: [...page.people, ...older], tally: tallyOfPage(page) };
}

export function PeopleList({
    searchId,
    filter,
    onFilter,
}: {
    searchId?: string;
    filter: StageFilter;
    onFilter: (next: StageFilter) => void;
}) {
    const [state, setState] = useState<State>({ status: "loading", tally: NO_TALLY });
    const [query, setQuery] = useState("");
    const [applied, setApplied] = useState("");
    // Only the newest read of the first page is applied, and Show more for an earlier query is dropped.
    const latest = useRef(0);
    const view = useRef(0);
    const showSearch = !searchId;
    const stage = useMemo(() => (filter === "all" ? undefined : [filter]), [filter]);

    const load = useCallback(
        async (quiet: boolean) => {
            const request = ++latest.current;
            if (!quiet) setState((s) => ({ status: "loading", tally: tallyOf(s) }));
            try {
                const page = await listPeople({ search: searchId, stage, q: applied, limit: PAGE });
                if (request !== latest.current) return;
                setState((s) =>
                    withFirstPage(quiet ? s : { status: "loading", tally: tallyOf(s) }, page),
                );
            } catch (error) {
                if (request !== latest.current) return;
                setState((s) => (quiet && s.status === "ready" ? s : { status: "failed", error }));
            }
        },
        [searchId, stage, applied],
    );

    useEffect(() => {
        view.current++;
        load(false).catch(() => undefined);
        const timer = setInterval(() => {
            if (document.visibilityState === "visible") load(true).catch(() => undefined);
        }, POLL_MS);
        return () => {
            clearInterval(timer);
        };
    }, [load]);

    useEffect(() => {
        const timer = setTimeout(() => {
            setApplied(query.trim());
        }, 250);
        return () => {
            clearTimeout(timer);
        };
    }, [query]);

    async function more(before: string) {
        const current = view.current;
        const update = (next: (s: Ready) => Ready) => {
            setState((s) => (current === view.current && s.status === "ready" ? next(s) : s));
        };
        update((s) => ({ ...s, more: "loading" }));
        try {
            const page = await listPeople({
                search: searchId,
                stage,
                q: applied,
                before,
                limit: PAGE,
            });
            update((s) => {
                const seen = new Set(s.rows.map((r) => r.candidate_id));
                return {
                    ...s,
                    rows: [...s.rows, ...page.people.filter((r) => !seen.has(r.candidate_id))],
                    paged: true,
                    before: page.before,
                    more: "idle",
                };
            });
        } catch {
            update((s) => ({ ...s, more: "failed" }));
        }
    }

    const { counts, everyone } = tallyOf(state);
    const rows = state.status === "ready" ? state.rows : [];
    const before = state.status === "ready" ? state.before : null;

    return (
        <div>
            <div className="flex flex-wrap items-end gap-3 border-b border-line">
                <div
                    role="tablist"
                    aria-label="Stages"
                    className="-mb-px flex min-w-0 flex-1 gap-1 overflow-x-auto"
                >
                    {filterTabs(counts, filter).map((f) => (
                        <button
                            key={f}
                            type="button"
                            role="tab"
                            aria-selected={filter === f}
                            onClick={() => {
                                onFilter(f);
                            }}
                            className={cx(
                                "flex cursor-pointer items-center gap-1.5 border-0 border-b-2 bg-transparent px-2.5 pt-2 pb-2.5 text-[13.5px] whitespace-nowrap",
                                filter === f
                                    ? "border-ink font-medium text-ink"
                                    : "border-transparent text-mute hover:text-ink",
                            )}
                        >
                            {FILTER_LABELS[f]}
                            <b className="font-mono text-xs font-medium text-faint">
                                {f === "all" ? everyone : (counts[f] ?? 0)}
                            </b>
                        </button>
                    ))}
                </div>
                {showSearch ? (
                    <label className="mb-1.5 flex items-center gap-1.5 text-faint max-sm:w-full">
                        <Icon name="search" size={14} />
                        <span className="sr-only">Find a person by name</span>
                        <input
                            value={query}
                            onChange={(e) => {
                                setQuery(e.target.value);
                            }}
                            placeholder="Find by name"
                            className={cx(
                                inputClass,
                                "w-[180px] py-[5px] text-[13px] max-sm:w-full",
                            )}
                        />
                    </label>
                ) : null}
            </div>

            {state.status === "loading" ? (
                <div aria-busy="true" aria-label="Loading people" className="pt-4">
                    {[0, 1, 2].map((i) => (
                        <div key={i} className="flex items-center gap-3 border-b border-line py-3">
                            <div className="size-8 animate-pulse rounded-full bg-soft2" />
                            <div className="h-2.5 w-[46%] animate-pulse rounded-[5px] bg-soft2" />
                        </div>
                    ))}
                </div>
            ) : state.status === "failed" ? (
                <div className="flex items-center gap-3 pt-5">
                    <p role="alert" className="m-0 flex-1 text-[14px] text-mute">
                        {describeError(state.error, "People couldn't be loaded.")}
                    </p>
                    <Button
                        size="sm"
                        onClick={() => {
                            load(false).catch(() => undefined);
                        }}
                    >
                        Try again
                    </Button>
                </div>
            ) : rows.length === 0 ? (
                <EmptyRow icon="users" className="mt-4 rounded-xl border border-line">
                    {applied
                        ? `No one matches "${applied}".`
                        : filter === "all"
                          ? searchId
                              ? "No one yet. Parley adds people here once the search is running."
                              : "No one yet. People Parley finds or you add show up here."
                          : `No one is ${FILTER_LABELS[filter].toLowerCase()} right now.`}
                </EmptyRow>
            ) : (
                <>
                    <ul aria-label="People" className="m-0 list-none p-0">
                        {rows.map((row) => (
                            <li key={row.candidate_id} className="border-b border-line">
                                <button
                                    type="button"
                                    data-candidate={row.candidate_id}
                                    onClick={() => {
                                        openCandidate(row.candidate_id);
                                    }}
                                    className="grid w-full cursor-pointer grid-cols-[32px_minmax(0,1fr)_auto_auto] items-center gap-3 border-0 bg-transparent px-1 py-3 text-left text-ink hover:bg-soft max-sm:grid-cols-[32px_minmax(0,1fr)_auto]"
                                >
                                    <Avatar name={row.name} seed={row.person_id} size="sm" />
                                    <span className="min-w-0">
                                        <b className="block truncate text-[14px] font-semibold">
                                            {row.name}
                                        </b>
                                        <span className="block truncate text-[12.5px] text-mute">
                                            {[roleOf(row), showSearch ? row.search_title : ""]
                                                .filter(Boolean)
                                                .join(" · ")}
                                        </span>
                                        {rowStatus(row) ? (
                                            <span className="block truncate text-[12.5px] text-faint">
                                                {rowStatus(row)}
                                            </span>
                                        ) : null}
                                    </span>
                                    <span className="text-[12.5px] whitespace-nowrap text-mute max-sm:hidden">
                                        {row.handoff_waiting
                                            ? "Handed to you"
                                            : STAGE_LABELS[row.stage]}
                                    </span>
                                    <FitScore score={row.fit} />
                                </button>
                            </li>
                        ))}
                    </ul>
                    {before !== null ? (
                        <div className="flex items-center justify-center gap-3 pt-3">
                            {state.more === "failed" ? (
                                <span role="alert" className="text-[12.5px] text-bad">
                                    More people couldn't be loaded.
                                </span>
                            ) : null}
                            <Button
                                variant="ghost"
                                size="sm"
                                busy={state.more === "loading"}
                                onClick={() => {
                                    more(before).catch(() => undefined);
                                }}
                            >
                                Show more
                            </Button>
                        </div>
                    ) : null}
                </>
            )}
        </div>
    );
}
