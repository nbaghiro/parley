/* People by stage, from GET /api/people: everyone across searches on the People screen, or one
   search's people in its Pipeline view. Each row opens the person sheet. The stage tabs carry
   counts, a name filter narrows the list, and older people page in with Show more. */

import { useCallback, useEffect, useRef, useState } from "react";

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
/** How often the list is read again while it's open, for people Parley adds or moves. */
export const PEOPLE_POLL_MS = 20_000;

type State =
  | { status: "loading" }
  | { status: "failed"; error: unknown }
  | { status: "ready"; rows: PeopleRow[]; counts: PeoplePage["counts"]; total: number; before: string | null; more: "idle" | "loading" | "failed" };

export function PeopleList({
  searchId,
  filter,
  onFilter,
  showSearch = !searchId,
  allowQuery = !searchId,
}: {
  searchId?: string;
  filter: StageFilter;
  onFilter: (next: StageFilter) => void;
  showSearch?: boolean;
  allowQuery?: boolean;
}) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [query, setQuery] = useState("");
  const [applied, setApplied] = useState("");
  const live = useRef(true);

  const load = useCallback(
    async (quiet: boolean) => {
      if (!quiet) setState({ status: "loading" });
      try {
        const page = await listPeople({ search: searchId, stage: filter === "all" ? undefined : [filter], q: applied, limit: PAGE });
        if (!live.current) return;
        setState({ status: "ready", rows: page.people, counts: page.counts, total: page.total, before: page.before, more: "idle" });
      } catch (error) {
        if (!live.current) return;
        setState((s) => (quiet && s.status === "ready" ? s : { status: "failed", error }));
      }
    },
    [searchId, filter, applied],
  );

  useEffect(() => {
    live.current = true;
    load(false).catch(() => undefined);
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") load(true).catch(() => undefined);
    }, PEOPLE_POLL_MS);
    return () => {
      live.current = false;
      clearInterval(timer);
    };
  }, [load]);

  // The name filter applies a moment after typing stops.
  useEffect(() => {
    const timer = setTimeout(() => setApplied(query.trim()), 250);
    return () => clearTimeout(timer);
  }, [query]);

  async function more() {
    if (state.status !== "ready" || !state.before) return;
    setState({ ...state, more: "loading" });
    try {
      const page = await listPeople({ search: searchId, stage: filter === "all" ? undefined : [filter], q: applied, before: state.before, limit: PAGE });
      setState({ ...state, rows: [...state.rows, ...page.people], before: page.before, more: "idle" });
    } catch {
      setState({ ...state, more: "failed" });
    }
  }

  const counts = state.status === "ready" ? state.counts : {};
  const all = Object.values(counts).reduce((sum, n) => sum + n, 0);

  return (
    <div>
      <div className="flex flex-wrap items-end gap-3 border-b border-line">
        <div role="tablist" aria-label="Stages" className="-mb-px flex min-w-0 flex-1 gap-1 overflow-x-auto">
          {filterTabs(counts, filter).map((f) => (
            <button
              key={f}
              type="button"
              role="tab"
              aria-selected={filter === f}
              onClick={() => onFilter(f)}
              className={cx(
                "flex cursor-pointer items-center gap-1.5 border-0 border-b-2 bg-transparent px-2.5 pt-2 pb-2.5 text-[13.5px] whitespace-nowrap",
                filter === f ? "border-ink font-medium text-ink" : "border-transparent text-mute hover:text-ink",
              )}
            >
              {FILTER_LABELS[f]}
              <b className="font-mono text-xs font-medium text-faint">{f === "all" ? all : (counts[f] ?? 0)}</b>
            </button>
          ))}
        </div>
        {allowQuery ? (
          <label className="mb-1.5 flex items-center gap-1.5 text-faint max-sm:w-full">
            <Icon name="search" size={14} />
            <span className="sr-only">Find a person by name</span>
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Find by name"
              className={cx(inputClass, "w-[180px] py-[5px] text-[13px] max-sm:w-full")}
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
          <Button size="sm" onClick={() => load(false).catch(() => undefined)}>
            Try again
          </Button>
        </div>
      ) : state.rows.length === 0 ? (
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
            {state.rows.map((row) => (
              <li key={row.candidate_id} className="border-b border-line">
                <button
                  type="button"
                  onClick={() => openCandidate(row.candidate_id)}
                  className="grid w-full cursor-pointer grid-cols-[32px_minmax(0,1fr)_auto_auto] items-center gap-3 border-0 bg-transparent px-1 py-3 text-left text-ink hover:bg-soft max-sm:grid-cols-[32px_minmax(0,1fr)_auto]"
                >
                  <Avatar name={row.name} seed={row.person_id} size="sm" />
                  <span className="min-w-0">
                    <b className="block truncate text-[14px] font-semibold">{row.name}</b>
                    <span className="block truncate text-[12.5px] text-mute">
                      {[roleOf(row), showSearch ? row.search_title : ""].filter(Boolean).join(" · ")}
                    </span>
                    {rowStatus(row) ? <span className="block truncate text-[12.5px] text-faint">{rowStatus(row)}</span> : null}
                  </span>
                  <span className="text-[12.5px] whitespace-nowrap text-mute max-sm:hidden">{STAGE_LABELS[row.stage]}</span>
                  <FitScore score={row.fit} />
                </button>
              </li>
            ))}
          </ul>
          {state.before ? (
            <div className="flex items-center justify-center gap-3 pt-3">
              {state.more === "failed" ? (
                <span role="alert" className="text-[12.5px] text-bad">
                  More people couldn't be loaded.
                </span>
              ) : null}
              <Button variant="ghost" size="sm" busy={state.more === "loading"} onClick={() => more().catch(() => undefined)}>
                Show more
              </Button>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}
