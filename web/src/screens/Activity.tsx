/* Activity: what Parley and the recruiter did, across searches, newest first, in the recruiter's
   words ("Sent the intro to Priya", "Skipped 4 agency profiles"). Each row links to its search
   or person. Older rows page in with Show older. */

import { useCallback, useEffect, useRef, useState } from "react";

import { listActivity, mergeNewer, type ActivityEntry } from "@/lib/api/activity";
import { describeError } from "@/lib/api/http";
import { openCandidate } from "@/lib/candidate";
import { needsOf, useSearches } from "@/lib/searches";
import { groupByDay, timeLabel } from "@/thread/days";
import { Button } from "@/ui/Button";
import { EmptyRow } from "@/ui/EmptyState";
import { Link } from "@/ui/Link";
import { TopBar } from "@/ui/TopBar";
import { cx } from "@/ui/cx";

const PAGE = 50;
export const ACTIVITY_POLL_MS = 15_000;

type State =
  | { status: "loading" }
  | { status: "failed"; error: unknown }
  | { status: "ready"; entries: ActivityEntry[]; before: string | null; more: "idle" | "loading" | "failed" };


const ACTOR_LABELS: Record<string, string> = { you: "You", parley: "Parley", system: "Parley" };

export function Activity() {
  const [state, setState] = useState<State>({ status: "loading" });
  const searches = useSearches();
  const live = useRef(true);

  const load = useCallback(async (quiet: boolean) => {
    try {
      const page = await listActivity({ limit: PAGE });
      if (!live.current) return;
      setState((s) =>
        quiet && s.status === "ready"
          ? { ...s, entries: mergeNewer(s.entries, page.entries) }
          : { status: "ready", entries: page.entries, before: page.before, more: "idle" },
      );
    } catch (error) {
      if (!live.current) return;
      setState((s) => (quiet && s.status === "ready" ? s : { status: "failed", error }));
    }
  }, []);

  useEffect(() => {
    live.current = true;
    load(false).catch(() => undefined);
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") load(true).catch(() => undefined);
    }, ACTIVITY_POLL_MS);
    return () => {
      live.current = false;
      clearInterval(timer);
    };
  }, [load]);

  async function older() {
    if (state.status !== "ready" || !state.before) return;
    setState({ ...state, more: "loading" });
    try {
      const page = await listActivity({ before: state.before, limit: PAGE });
      setState({ ...state, entries: [...state.entries, ...page.entries], before: page.before, more: "idle" });
    } catch {
      setState({ ...state, more: "failed" });
    }
  }

  const titleOf = (id: string | null) => (id ? (searches.searches.find((s) => s.id === id)?.title ?? "") : "");
  // Days newest first, each listing its entries newest first.
  const days = state.status === "ready" ? groupByDay([...state.entries].reverse()).reverse() : [];

  return (
    <>
      <TopBar parts={["Activity"]} need={needsOf(searches)} />
      <div className="flex-1 overflow-auto">
        <div className="mx-auto max-w-column px-6 pt-5 pb-24 max-md:px-4">
          <h1 className="mx-0 mt-3 mb-2 font-prose text-[34px] leading-[1.15] font-medium tracking-[-0.015em]">Activity</h1>
          <p className="m-0 mb-4 max-w-[60ch] text-[15px] leading-[1.55] text-mute">
            What Parley and you did, across your searches. Anything that needs you is in Needs you.
          </p>

          {state.status === "loading" ? (
            <div aria-busy="true" aria-label="Loading activity" className="pt-2">
              {[0, 1, 2, 3].map((i) => (
                <div key={i} className="mt-3 h-2.5 animate-pulse rounded-[5px] bg-soft2" style={{ width: `${70 - i * 9}%` }} />
              ))}
            </div>
          ) : state.status === "failed" ? (
            <div className="flex items-center gap-3 pt-4">
              <p role="alert" className="m-0 flex-1 text-[14px] text-mute">
                {describeError(state.error, "Activity couldn't be loaded.")}
              </p>
              <Button
                size="sm"
                onClick={() => {
                  setState({ status: "loading" });
                  load(false).catch(() => undefined);
                }}
              >
                Try again
              </Button>
            </div>
          ) : state.entries.length === 0 ? (
            <EmptyRow icon="clock" className="mt-2 rounded-xl border border-line">
              Nothing yet. What Parley does for your searches, and what you decide, is listed here.
            </EmptyRow>
          ) : (
            <>
              {days.map((day) => (
                <section key={day.key} aria-label={day.label} className="mt-5">
                  <h2 className="m-0 mb-1 text-xs font-medium text-faint">{day.label}</h2>
                  <ol className="m-0 list-none p-0">
                    {[...day.items].reverse().map((e) => {
                      const search = titleOf(e.search_id);
                      return (
                        <li key={e.id} className="grid grid-cols-[72px_minmax(0,1fr)] gap-3 border-t border-line py-2.5 text-[13.5px] first:border-t-0 max-sm:grid-cols-1 max-sm:gap-0.5">
                          <time dateTime={e.created_at} className="pt-px font-mono text-xs text-faint">
                            {timeLabel(new Date(e.created_at))}
                          </time>
                          <div className="min-w-0">
                            <span className={cx("mr-1.5 text-[12.5px] font-medium", e.actor === "you" ? "text-ink" : "text-mute")}>
                              {ACTOR_LABELS[e.actor] ?? e.who}
                            </span>
                            {e.candidate_id ? (
                              <button
                                type="button"
                                onClick={() => openCandidate(e.candidate_id!)}
                                className="cursor-pointer border-0 bg-transparent p-0 text-left text-ink hover:underline"
                              >
                                {e.text}
                              </button>
                            ) : (
                              <span>{e.text}</span>
                            )}
                            {e.why || search ? (
                              <small className="mt-0.5 block text-[12.5px] text-mute">
                                {e.why ?? ""}
                                {e.why && search ? " · " : ""}
                                {search && e.search_id ? (
                                  <Link to={`/searches/${encodeURIComponent(e.search_id)}`} className="text-mute no-underline hover:text-ink hover:underline">
                                    {search}
                                  </Link>
                                ) : null}
                              </small>
                            ) : null}
                          </div>
                        </li>
                      );
                    })}
                  </ol>
                </section>
              ))}
              {state.before ? (
                <div className="flex items-center justify-center gap-3 pt-4">
                  {state.more === "failed" ? (
                    <span role="alert" className="text-[12.5px] text-bad">
                      Older activity couldn't be loaded.
                    </span>
                  ) : null}
                  <Button variant="ghost" size="sm" busy={state.more === "loading"} onClick={() => older().catch(() => undefined)}>
                    Show older
                  </Button>
                </div>
              ) : null}
            </>
          )}
        </div>
      </div>
    </>
  );
}
