/* The candidate sheet's outreach (M4, M5): the reply card for their latest reply and the drafts
   waiting for this person, as the same cards the thread shows, a short history of what was sent
   and what they replied, and a link to the whole conversation. The list
   is read from `GET /api/messages?candidate={id}` and read again after a draft's action and every
   few seconds while the sheet is open, so a draft the Writer adds after an approval shows up. */

import { useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

import { Waiting } from "@/app/Waiting";
import { CardEventsContext, type CardEvents } from "@/cards/types";
import { listCandidateMessages, type Message } from "@/lib/api/conversation";
import { describeError } from "@/lib/api/http";
import { closeCandidate, conversationPath } from "@/lib/candidate";
import { firstName } from "@/lib/format";
import { history, historyLine, historyWho, shortDate, waitingDrafts } from "@/lib/outreach";
import { Button } from "@/ui/Button";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";

const POLL_MS = 4000;

type State = { status: "loading" } | { status: "ready"; messages: Message[] } | { status: "failed"; error: unknown };

export function CandidateMessages({ candidateId, name }: { candidateId: string; name: string }) {
  const [state, setState] = useState<State>({ status: "loading" });
  const live = useRef(true);

  const load = useCallback(async () => {
    try {
      const messages = await listCandidateMessages(candidateId);
      if (live.current) setState({ status: "ready", messages });
    } catch (error) {
      // A failed poll keeps what's on screen; only a first load shows the failure.
      if (live.current) setState((s) => (s.status === "ready" ? s : { status: "failed", error }));
    }
  }, [candidateId]);

  useEffect(() => {
    live.current = true;
    void load();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, POLL_MS);
    return () => {
      live.current = false;
      clearInterval(timer);
    };
  }, [load]);

  const parent = useContext(CardEventsContext);
  const events = useMemo<CardEvents>(() => ({ ...parent, onActed: () => void load() }), [parent, load]);

  if (state.status === "loading") {
    return (
      <section aria-label="Outreach" aria-busy="true" className="border-t border-line py-4">
        <h3 className="m-0 mb-2.5 text-[12.5px] font-medium text-faint">Outreach</h3>
        <div className="h-2.5 w-[52%] animate-pulse rounded-[5px] bg-soft2" />
      </section>
    );
  }

  if (state.status === "failed") {
    return (
      <section aria-label="Outreach" className="border-t border-line py-4">
        <h3 className="m-0 mb-2.5 text-[12.5px] font-medium text-faint">Outreach</h3>
        <div className="flex items-center gap-3">
          <p role="alert" className="m-0 flex-1 text-[13px] text-mute">
            {describeError(state.error, "This person's messages couldn't be loaded.")}
          </p>
          <Button
            size="sm"
            onClick={() => {
              setState({ status: "loading" });
              void load();
            }}
          >
            Try again
          </Button>
        </div>
      </section>
    );
  }

  const drafts = waitingDrafts(state.messages);
  const past = history(state.messages);
  const first = firstName(name);
  const replied = state.messages.some((m) => m.speaker === "candidate");

  return (
    <CardEventsContext.Provider value={events}>
      <section aria-label="Outreach" className="border-t border-line py-4">
        <h3 className="m-0 mb-1 flex items-center text-[12.5px] font-medium text-faint">
          Outreach
          {past.length > 0 ? (
            <Link
              to={conversationPath(candidateId)}
              onClick={() => closeCandidate()}
              className="ml-auto text-[12.5px] font-medium text-acc no-underline hover:underline"
            >
              Open conversation
            </Link>
          ) : null}
        </h3>
        {drafts.length === 0 && past.length === 0 && !replied ? (
          <p className="m-0 text-[13px] text-faint">Nothing drafted or sent yet. Parley drafts an intro after you approve someone.</p>
        ) : null}
        <Waiting messages={state.messages} />
        {past.length > 0 ? (
          <ol aria-label="Sent and received" className="m-0 mt-3 list-none p-0">
            {past.map((m) => (
              <li key={m.id} className="grid grid-cols-[16px_44px_minmax(0,1fr)_auto] items-center gap-2 border-t border-line py-2 text-[13px] first:border-t-0">
                <span className="text-faint">
                  <Icon name={m.channel === "linkedin" ? "linkedin" : "mail"} size={12} />
                </span>
                <b className="font-medium">{historyWho(m, first)}</b>
                <span className="truncate text-mute">{historyLine(m)}</span>
                <time className="font-mono text-xs text-faint">{shortDate(m.sent_at ?? m.created_at)}</time>
              </li>
            ))}
          </ol>
        ) : null}
      </section>
    </CardEventsContext.Provider>
  );
}
