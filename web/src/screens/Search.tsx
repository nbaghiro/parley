/* A search's conversation (plan 3.3, d2's search screen): the top bar's chip opens "About this
   search", the thread fills the 720px column, and the composer floats at the bottom. A message
   handed over from New search is sent as soon as the thread opens. */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { STATUS_LABELS } from "@/cards/plan";
import { CardEventsContext, type CardEvents } from "@/cards/types";
import { getSearch, setSearchStatus, type Message, type Search as SearchRow, type Upload } from "@/lib/api/conversation";
import { ApiError, describeError } from "@/lib/api/http";
import { cardShowsSearch, cardStore, changedByReply } from "@/lib/cards";
import { isPlainKey, isTypingTarget } from "@/lib/keys";
import { takePendingMessage } from "@/lib/pending";
import { readFlag, writeFlag } from "@/lib/prefs";
import { navigate } from "@/lib/router";
import { approvalLine } from "@/lib/rules";
import { reloadSearches, useSearches } from "@/lib/searches";
import { useMe } from "@/lib/session";
import { useAttachments } from "@/thread/attachments";
import { Composer, type ComposerHandle } from "@/thread/Composer";
import { Thread } from "@/thread/Thread";
import { useConversation } from "@/thread/useConversation";
import { Button } from "@/ui/Button";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";
import { TopBar } from "@/ui/TopBar";
import { NotYet } from "@/screens/NotYet";

import { AboutSearch } from "./AboutSearch";

const PANEL_KEY = "parley.about.open";

/** How often a live search's thread is read for the Sourcer's messages (the worker posts them). */
export const THREAD_POLL_MS = 3000;

type SearchState = { status: "loading" } | { status: "failed"; error: unknown } | { status: "ready"; search: SearchRow };

const CHIPS: Record<SearchRow["status"], string[]> = {
  draft: ["Make it remote anywhere in Canada", "Raise the fit line to 85", "Add a LinkedIn note on day 3"],
  live: ["Show me the proposed people", "Lower the fit line to 75", "What are the must-haves?"],
  paused: ["What are the must-haves?"],
  closed: [],
};

export function Search({ id }: { id: string }) {
  const [state, setState] = useState<SearchState>({ status: "loading" });

  const load = useCallback(() => {
    let live = true;
    getSearch(id).then(
      (search) => live && setState({ status: "ready", search }),
      (error: unknown) => live && setState({ status: "failed", error }),
    );
    return () => {
      live = false;
    };
  }, [id]);

  // The screen is keyed on the id (App.tsx), so a new search starts from "loading".
  useEffect(() => load(), [load]);

  if (state.status === "failed" && state.error instanceof ApiError && (state.error.status === 404 || state.error.status === 422)) {
    return <SearchNotFound />;
  }
  return <SearchConversation key={id} id={id} state={state} setState={setState} reloadSearch={load} />;
}

/** The files a stored message carried, as uploads to send again. */
function filesOf(message: Message): Upload[] {
  return message.cards
    .filter((c) => c.type === "file")
    .map((c) => ({ key: c.ref.slice(c.ref.indexOf(":") + 1), name: "Attached file", pages: null, text: "" }));
}

export function SearchNotFound() {
  return (
    <NotYet title="Search not found">
      <p>There's no search at this address. It may have been deleted, or it belongs to another account.</p>
      <p>
        <Link to="/" className="font-medium text-ink underline underline-offset-[3px]">
          Go to Today
        </Link>
      </p>
    </NotYet>
  );
}

function SearchConversation({
  id,
  state,
  setState,
  reloadSearch,
}: {
  id: string;
  state: SearchState;
  setState: (s: SearchState) => void;
  reloadSearch: () => void;
}) {
  const me = useMe();
  const searches = useSearches();
  const summary = searches.searches.find((s) => s.id === id);
  const search = state.status === "ready" ? state.search : null;
  const title = search?.title ?? summary?.title ?? "Search";
  const status = search?.status ?? summary?.status ?? null;

  const [panel, setPanel] = useState(() => readFlag(PANEL_KEY));
  const [draft, setDraft] = useState("");
  const [sendError, setSendError] = useState<string | null>(null);
  const [statusBusy, setStatusBusy] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);
  const attachments = useAttachments();
  const composer = useRef<ComposerHandle>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const column = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  // Following the bottom as content grows lasts until the recruiter touches the thread (so
  // opening a section editor doesn't scroll it away) and starts again when they send.
  const follow = useRef(true);

  const refreshAround = useCallback(() => {
    reloadSearch();
    void reloadSearches();
  }, [reloadSearch]);

  const { state: convo, send, loadEarlier, reload } = useConversation(id, {
    onReplyDone: (shown) => {
      // Parley may have changed the brief from chat: every plan card for this search, the
      // panel and the sidebar read it again. So do the cards the reply showed, which the run
      // may have changed (a rewritten answer on a reply card already in the thread).
      cardStore.refresh((key) => changedByReply(key, id, shown));
      refreshAround();
    },
    // The Sourcer found people or raised a notice: the cards about this search and the sidebar's
    // counts read again.
    onArrived: () => {
      cardStore.refresh((key) => cardShowsSearch(key, id));
      refreshAround();
    },
    pollMs: status === "live" ? THREAD_POLL_MS : 0,
  });

  const togglePanel = useCallback(() => {
    setPanel((open) => {
      writeFlag(PANEL_KEY, !open);
      return !open;
    });
  }, []);
  const closePanel = useCallback(() => {
    writeFlag(PANEL_KEY, false);
    setPanel(false);
  }, []);

  const submit = useCallback(
    async (body: string, files = attachments.ready) => {
      setSendError(null);
      setDraft("");
      attachments.clear();
      pinned.current = true;
      follow.current = true;
      const result = await send(body, files);
      if (!result.ok) {
        setDraft(body);
        setSendError(result.error);
      }
    },
    [attachments, send],
  );

  // Kept current for the card events below, which shouldn't change identity on every message.
  const latest = useRef({ messages: convo.messages, submit });
  useEffect(() => {
    latest.current = { messages: convo.messages, submit };
  });

  const events = useMemo<CardEvents>(
    () => ({
      onActed: (card, verb) => {
        if (card.type === "plan" || card.ref.startsWith("search:")) refreshAround();
        // A notice's retry resolves it; sending the recruiter's message again is the web app's
        // half (api/app/cards/notice.py).
        // `open_settings` resolves the notice on the API; going to Settings is the web's half.
        if (card.type === "notice" && verb === "open_settings") navigate("/settings");
        if (card.type === "notice" && verb === "retry") {
          const messageId = (card.data as { message_id?: unknown }).message_id;
          const original = latest.current.messages.find((m) => m.id === messageId);
          if (original) void latest.current.submit(original.body, filesOf(original));
        }
      },
    }),
    [refreshAround],
  );

  // A first message handed over from New search. The timer lets StrictMode's mount, unmount and
  // mount settle, so the stream starts once and isn't aborted by the first unmount.
  useEffect(() => {
    const timer = setTimeout(() => {
      const message = takePendingMessage(id);
      if (message) void submit(message.body, message.files);
    }, 0);
    return () => clearTimeout(timer);
    // Only on opening the thread.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  // "/" puts the cursor in the composer from anywhere outside a text field.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (isTypingTarget(event.target)) return;
      if (isPlainKey(event, "/")) {
        event.preventDefault();
        composer.current?.focus();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Keep the newest message in view while the recruiter is at the bottom, including when cards
  // finish loading and the thread grows under them.
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [convo.messages, convo.reply, convo.outgoing, convo.status]);
  useEffect(() => {
    const el = scroller.current;
    const inner = column.current;
    if (!el || !inner || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      if (follow.current && pinned.current) el.scrollTop = el.scrollHeight;
    });
    observer.observe(inner);
    return () => observer.disconnect();
  }, []);

  async function changeStatus(next: SearchRow["status"]): Promise<boolean> {
    setStatusBusy(true);
    setStatusError(null);
    try {
      const updated = await setSearchStatus(id, next);
      setState({ status: "ready", search: updated });
      cardStore.refresh((key) => cardShowsSearch(key, id));
      void reloadSearches();
      return true;
    } catch (error) {
      setStatusError(describeError(error, "The search couldn't be changed. Try again."));
      return false;
    } finally {
      setStatusBusy(false);
    }
  }

  const statusAction =
    status === "live" ? (
      <Button variant="ghost" size="sm" busy={statusBusy} onClick={() => void changeStatus("paused")}>
        <Icon name="pause" size={13} />
        Pause
      </Button>
    ) : status === "paused" ? (
      <Button variant="ghost" size="sm" busy={statusBusy} onClick={() => void changeStatus("live")}>
        <Icon name="play" size={13} />
        Resume
      </Button>
    ) : null;

  const empty = convo.status === "ready" && convo.messages.length === 0 && !convo.outgoing && !convo.reply;

  return (
    <CardEventsContext.Provider value={events}>
      <div className="relative flex min-h-0 flex-1">
        <div className="relative flex min-w-0 flex-1 flex-col">
          <TopBar
            parts={status ? [title, STATUS_LABELS[status]] : [title]}
            need={summary?.needs ?? 0}
            onChip={togglePanel}
            chipExpanded={panel}
            chipLabel="About this search"
            actions={statusAction}
          />
          <h1 className="sr-only">{title}</h1>
          {statusError && !panel ? (
            <p role="alert" className="mx-auto mt-0 mb-2 w-full max-w-[720px] px-6 text-[13px] text-bad">
              {statusError}
            </p>
          ) : null}
          <div
            ref={scroller}
            className="flex-1 overflow-auto"
            onPointerDown={() => (follow.current = false)}
            onWheel={() => (follow.current = false)}
            onTouchMove={() => (follow.current = false)}
            onScroll={(e) => {
              const el = e.currentTarget;
              pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
            }}
          >
            <div ref={column} className="mx-auto max-w-column px-6 pt-5 pb-[240px] max-md:px-4">
              {convo.status === "loading" && convo.messages.length === 0 ? (
                <div aria-busy="true" className="pt-6">
                  <p className="m-0 mb-4 text-center text-[13px] text-faint">Loading the conversation.</p>
                  <div className="h-2.5 w-[60%] animate-pulse rounded-[5px] bg-soft2" />
                  <div className="mt-3 h-2.5 w-[86%] animate-pulse rounded-[5px] bg-soft2" />
                  <div className="mt-3 h-2.5 w-[72%] animate-pulse rounded-[5px] bg-soft2" />
                </div>
              ) : convo.status === "failed" ? (
                <div className="flex flex-col items-center gap-3 pt-[10vh] text-center">
                  <p role="alert" className="m-0 max-w-[48ch] text-[14px] text-mute">
                    {describeError(convo.error, "The conversation couldn't be loaded.")}
                  </p>
                  <Button size="sm" onClick={() => reload()}>
                    Try again
                  </Button>
                </div>
              ) : empty ? (
                <div className="pt-[10vh] text-center">
                  <p className="m-0 font-prose text-[22px] leading-[1.3]">Nothing here yet.</p>
                  <p className="mx-auto mt-2 mb-0 max-w-[46ch] text-[14px] text-mute">
                    Paste the job description below or attach the PDF, and Parley will reply with a plan you can change before
                    anything runs.
                  </p>
                </div>
              ) : (
                <Thread
                  messages={convo.messages}
                  recruiterName={me.user.name}
                  outgoing={convo.outgoing}
                  reply={convo.reply}
                  sending={convo.sending}
                  hasEarlier={convo.hasEarlier}
                  loadingEarlier={convo.loadingEarlier}
                  earlierError={convo.earlierError}
                  onLoadEarlier={() => void loadEarlier()}
                />
              )}
            </div>
          </div>
          <div className="pointer-events-none absolute inset-x-0 bottom-0 bg-[linear-gradient(to_bottom,transparent,var(--bg)_30px)] px-6 pt-9 pb-[18px] max-md:px-3">
            <div className="pointer-events-auto mx-auto max-w-column">
              {sendError ? (
                <p role="alert" className="m-0 mb-2 rounded-[10px] border border-line bg-card px-3 py-2 text-[13px] text-bad">
                  {sendError}
                </p>
              ) : null}
              <Composer
                ref={composer}
                value={draft}
                onChange={(v) => {
                  setDraft(v);
                  if (sendError) setSendError(null);
                }}
                onSubmit={(v) => void submit(v)}
                placeholder={
                  status === "draft" || empty
                    ? "Reply to adjust the plan"
                    : status === "live"
                      ? "Ask Parley, or paste a LinkedIn profile to add someone"
                      : "Ask Parley or give an instruction"
                }
                autonomy={approvalLine(me.rules.approval)}
                chips={status && convo.messages.length > 0 && !convo.sending ? CHIPS[status] : []}
                onAttach={attachments.add}
                attachments={attachments.items}
                onRemoveAttachment={attachments.remove}
                busy={convo.sending}
              />
              <p className="mt-2 mb-0 text-center text-[11.5px] text-faint">
                Parley drafts and proposes. Nothing is sent to a candidate until you approve it.
              </p>
            </div>
          </div>
        </div>
        {panel ? (
          <AboutSearch
            state={state}
            onRetry={reloadSearch}
            onClose={closePanel}
            onCloseSearch={() => changeStatus("closed")}
            closing={statusBusy}
            closeError={statusError}
          />
        ) : null}
      </div>
    </CardEventsContext.Provider>
  );
}
