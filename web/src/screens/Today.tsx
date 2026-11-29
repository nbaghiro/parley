/* Today (plan section 1): the centered prompt with the date, the question and the composer, and
   what needs the recruiter underneath. The Today thread arrives in M6; until then a message sent
   here can start a search, which is where Parley answers. */

import { useState } from "react";

import { describeError } from "@/lib/api/http";
import { startSearch } from "@/lib/pending";
import { formatDayLine, todayQuestion } from "@/lib/format";
import { approvalLine } from "@/lib/rules";
import { needsOf, useSearches } from "@/lib/searches";
import { useMe } from "@/lib/session";
import { Composer } from "@/thread/Composer";
import { Button } from "@/ui/Button";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";
import { TopBar } from "@/ui/TopBar";

export const NOT_YET_NOTE =
  "Parley answers inside a search for now. Start a search with this message and Parley will reply with a plan.";

export function Today({ now = new Date() }: { now?: Date }) {
  const me = useMe();
  const searches = useSearches();
  const [draft, setDraft] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const needs = needsOf(searches);
  const waiting = searches.searches.filter((s) => s.needs > 0);
  // What waits outside any search: a notice about Gmail, for example.
  const elsewhere = Math.max(0, needs - waiting.reduce((sum, s) => sum + s.needs, 0));

  return (
    <>
      <TopBar parts={["Today"]} need={needs} />
      <div className="flex-1 overflow-auto">
        <div className="mx-auto max-w-[720px] px-6 pt-[12vh] pb-24 max-md:px-4 max-md:pt-8">
          <div className="text-center text-[13px] text-faint">{formatDayLine(now)}</div>
          <h1 className="mx-0 mt-2.5 mb-[26px] text-center font-prose text-[44px] leading-[1.1] font-normal tracking-[-0.02em] max-md:text-[34px]">
            {todayQuestion(me.user.name, me.user.email)}
          </h1>

          <Composer
            big
            value={draft}
            onChange={(value) => {
              setDraft(value);
              if (note) setNote(null);
              if (startError) setStartError(null);
            }}
            onSubmit={() => setNote(NOT_YET_NOTE)}
            attachOffNote="Attach a job description from New search"
            placeholder="Describe a role, ask about a search, or give an instruction"
            autonomy={approvalLine(me.rules.approval)}
          />
          {note ? (
            <div className="mt-3 flex flex-col items-center gap-2">
              <p role="status" className="m-0 text-center text-[13px] text-mute">
                {note}
              </p>
              <Button
                size="sm"
                busy={starting}
                onClick={() => {
                  setStarting(true);
                  setStartError(null);
                  startSearch({ body: draft.trim(), files: [] }).catch((e: unknown) => {
                    setStarting(false);
                    setStartError(describeError(e, "The search couldn't be created. Try again."));
                  });
                }}
              >
                <Icon name="plus" size={13} />
                Start a search with this
              </Button>
              {startError ? (
                <p role="alert" className="m-0 text-center text-[13px] text-bad">
                  {startError}
                </p>
              ) : null}
            </div>
          ) : null}

          <section aria-labelledby="needs-title" className="mt-[34px] rounded-[14px] border border-line bg-card">
            <header className="flex items-center gap-2.5 border-b border-line py-[11px] pr-3 pl-4 text-[13.5px]">
              <b id="needs-title" className="font-semibold">
                Needs you
              </b>
              <span className="text-mute">
                {needs === 0 ? "Nothing waiting" : `${needs} item${needs === 1 ? "" : "s"}`}
              </span>
            </header>
            {waiting.length === 0 && elsewhere === 0 ? (
              <div className="grid grid-cols-[30px_minmax(0,1fr)] items-center gap-3 py-[11px] pr-3 pl-4">
                <span className="grid size-[30px] place-items-center rounded-[9px] bg-soft text-mute">
                  <Icon name="check" size={15} />
                </span>
                <div>
                  <b className="block text-sm font-medium">Nothing needs you right now</b>
                  <small className="text-[13px] text-mute">
                    {searches.status === "failed"
                      ? "Your searches couldn't be loaded, so this list may be incomplete."
                      : "People to approve, drafts and replies will appear here once a search is running."}
                  </small>
                </div>
              </div>
            ) : (
              [...waiting.map((s) => (
                <div
                  key={s.id}
                  className="grid grid-cols-[30px_minmax(0,1fr)_auto] items-center gap-3 border-t border-line py-[11px] pr-3 pl-4 first-of-type:border-t-0"
                >
                  <span className="grid size-[30px] place-items-center rounded-[9px] bg-hl text-hl-ink">
                    <Icon name="inbox" size={15} />
                  </span>
                  <div className="min-w-0">
                    <b className="block truncate text-sm font-medium">{s.title}</b>
                    <small className="text-[13px] text-mute">
                      {s.needs} item{s.needs === 1 ? "" : "s"} waiting for you
                    </small>
                  </div>
                  <Link
                    to={`/searches/${encodeURIComponent(s.id)}`}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-line2 bg-card px-2.5 py-[5px] text-[13px] font-medium text-ink no-underline hover:border-faint"
                  >
                    Open
                  </Link>
                </div>
              )),
              elsewhere > 0 ? (
                <div
                  key="elsewhere"
                  className="grid grid-cols-[30px_minmax(0,1fr)_auto] items-center gap-3 border-t border-line py-[11px] pr-3 pl-4 first-of-type:border-t-0"
                >
                  <span className="grid size-[30px] place-items-center rounded-[9px] bg-hl text-hl-ink">
                    <Icon name="inbox" size={15} />
                  </span>
                  <div className="min-w-0">
                    <b className="block truncate text-sm font-medium">Account checks</b>
                    <small className="text-[13px] text-mute">
                      {elsewhere} item{elsewhere === 1 ? "" : "s"} waiting for you
                    </small>
                  </div>
                  <Link
                    to="/needs"
                    className="inline-flex items-center gap-1.5 rounded-lg border border-line2 bg-card px-2.5 py-[5px] text-[13px] font-medium text-ink no-underline hover:border-faint"
                  >
                    Open
                  </Link>
                </div>
              ) : null]
            )}
          </section>
        </div>
      </div>
    </>
  );
}
