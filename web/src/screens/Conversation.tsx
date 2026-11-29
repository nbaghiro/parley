/* A candidate's conversation (plan 13 M5, d2's conversation screen): every email and LinkedIn
   message between the recruiter and this person as letters, oldest first, then the reply card
   for their latest reply and any drafts still waiting. The person panel on the right holds their
   fit, evidence and how to reach them; the top bar's chip opens and closes it.

   Messages come from `GET /api/messages?candidate={id}` and are read again every few seconds and
   after any card action, so an answer the worker sends shows up as a letter. When a read finds
   something changed (a message sent, a reply read, an answer drafted), the person panel and the
   cards under the letters are read again too, so the stage and the reply card keep up.

   Parley can't read LinkedIn, so under the letters the recruiter can paste in a reply the person
   sent there (the person card's `log_reply`). It's then handled like an email reply: the
   follow-ups stop and Parley reads it and drafts a LinkedIn answer. */

import { useCallback, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";

import { EMAIL_LABELS, STAGE_LABELS, originLabel, personKey, resultLabel, roleLine, toPersonData, type PersonData } from "@/cards/people";
import { CardEventsContext, type CardEvents } from "@/cards/types";
import { listCandidateMessages, type Message } from "@/lib/api/conversation";
import { ApiError, describeError } from "@/lib/api/http";
import { Waiting } from "@/app/Waiting";
import { cardStore, useCard } from "@/lib/cards";
import { firstName } from "@/lib/format";
import { letterTime, letters, otherDrafts, switchLabel, type Letter } from "@/lib/letters";
import { shortDate } from "@/lib/outreach";
import { readFlag, writeFlag } from "@/lib/prefs";
import { useMe } from "@/lib/session";
import { dayLabel, timeLabel } from "@/thread/days";
import { Avatar } from "@/ui/Avatar";
import { Button } from "@/ui/Button";
import { ContextPanel, PanelSection } from "@/ui/ContextPanel";
import { FitScore } from "@/ui/FitScore";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";
import { TopBar } from "@/ui/TopBar";
import { cx } from "@/ui/cx";
import { NotYet } from "@/screens/NotYet";

const PANEL_KEY = "parley.person.open";

/** How often the conversation is read again while it's open. */
export const CONVERSATION_POLL_MS = 4000;

type MessagesState = { status: "loading" } | { status: "ready"; messages: Message[] } | { status: "failed"; error: unknown };

export function Conversation({ id }: { id: string }) {
  const me = useMe();
  const { state: personState, retry: retryPerson } = useCard(personKey(id));
  const [messages, setMessages] = useState<MessagesState>({ status: "loading" });
  const [panel, setPanel] = useState(() => readFlag(PANEL_KEY, true));
  const live = useRef(true);
  const seen = useRef<string | null>(null);

  const load = useCallback(async () => {
    try {
      const rows = await listCandidateMessages(id);
      if (!live.current) return;
      const now = signature(rows);
      if (seen.current !== null && seen.current !== now) {
        // Something happened outside this page (the worker sent, read or drafted): the stage and
        // the cards under the letters may have moved with it.
        cardStore.refresh((key) => key === personKey(id) || key.startsWith("draft:") || key.startsWith("reply:"));
      }
      seen.current = now;
      setMessages({ status: "ready", messages: rows });
    } catch (error) {
      // A failed poll keeps what's on screen; only a first load shows the failure.
      if (live.current) setMessages((s) => (s.status === "ready" ? s : { status: "failed", error }));
    }
  }, [id]);

  useEffect(() => {
    live.current = true;
    seen.current = null;
    void load();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, CONVERSATION_POLL_MS);
    return () => {
      live.current = false;
      clearInterval(timer);
    };
  }, [load]);

  const events = useMemo<CardEvents>(
    () => ({
      onActed: (card) => {
        void load();
        // The answer's draft card and the person read again after an action on the reply.
        cardStore.refresh((key) => key !== card.key && (key === personKey(id) || key.startsWith("draft:") || key.startsWith("reply:")));
      },
    }),
    [load, id],
  );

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

  const notFound =
    personState.status === "missing" ||
    (messages.status === "failed" && messages.error instanceof ApiError && (messages.error.status === 404 || messages.error.status === 422));
  if (notFound) {
    return (
      <NotYet title="Candidate not found">
        <p>There's no candidate at this address. They may have been removed, or they belong to another account.</p>
        <p>
          <Link to="/needs" className="font-medium text-ink underline underline-offset-[3px]">
            Go to Needs you
          </Link>
        </p>
      </NotYet>
    );
  }

  const person = personState.status === "ready" && personState.card.type === "person" ? toPersonData(personState.card.data, personState.card.ref) : null;
  const name = person?.name ?? "Candidate";
  const first = firstName(name);

  return (
    <CardEventsContext.Provider value={events}>
      <div className="relative flex min-h-0 flex-1">
        <div className="relative flex min-w-0 flex-1 flex-col">
          <TopBar
            parts={person ? [name, ...(person.searchTitle ? [person.searchTitle] : []), STAGE_LABELS[person.stage]] : [name]}
            onChip={togglePanel}
            chipExpanded={panel}
            chipLabel={`About ${name}`}
            actions={
              person?.searchId ? (
                <Link
                  to={`/searches/${encodeURIComponent(person.searchId)}`}
                  className="inline-flex h-7 items-center gap-1.5 rounded-lg px-2.5 text-[12.5px] font-medium text-mute no-underline hover:bg-soft hover:text-ink"
                >
                  Open search
                </Link>
              ) : null
            }
          />
          <h1 className="sr-only">Conversation with {name}</h1>
          <div className="flex-1 overflow-auto">
            <div className="mx-auto max-w-column px-6 pt-5 pb-24 max-md:px-4">
              {messages.status === "loading" ? (
                <div aria-busy="true" className="pt-6">
                  <p className="m-0 mb-4 text-center text-[13px] text-faint">Loading the conversation.</p>
                  <div className="h-2.5 w-[60%] animate-pulse rounded-[5px] bg-soft2" />
                  <div className="mt-3 h-2.5 w-[86%] animate-pulse rounded-[5px] bg-soft2" />
                </div>
              ) : messages.status === "failed" ? (
                <div className="flex flex-col items-center gap-3 pt-[10vh] text-center">
                  <p role="alert" className="m-0 max-w-[48ch] text-[14px] text-mute">
                    {describeError(messages.error, "This conversation couldn't be loaded.")}
                  </p>
                  <Button
                    size="sm"
                    onClick={() => {
                      setMessages({ status: "loading" });
                      void load();
                    }}
                  >
                    Try again
                  </Button>
                </div>
              ) : (
                <>
                  <Letters messages={messages.messages} first={first} name={name} candidateId={id} me={{ name: me.user.name, email: me.user.email }} />
                  {person?.can.logReply ? <LinkedInReply candidateId={id} first={first} onAdded={load} /> : null}
                </>
              )}
            </div>
          </div>
        </div>
        {panel ? (
          <ContextPanel title={name} onClose={closePanel}>
            {personState.status === "loading" ? (
              <p aria-busy="true" className="text-[13px] text-mute">
                Loading this person.
              </p>
            ) : personState.status === "failed" ? (
              <div className="flex flex-col items-start gap-2">
                <p role="alert" className="m-0 text-[13px] text-mute">
                  {describeError(personState.error, "This person couldn't be loaded.")}
                </p>
                <Button size="sm" onClick={retryPerson}>
                  Try again
                </Button>
              </div>
            ) : person ? (
              <PersonDetails person={person} />
            ) : null}
          </ContextPanel>
        ) : null}
      </div>
    </CardEventsContext.Provider>
  );
}

/** What a read of the messages found, to tell whether anything changed since the last one. */
function signature(rows: readonly Message[]): string {
  return rows.map((m) => `${m.id}:${m.status ?? ""}:${m.intent ?? ""}`).join("|");
}

/* ---------- a reply from LinkedIn ---------- */

const replyField =
  "w-full rounded-lg border-0 bg-soft px-3 py-2.5 text-ink shadow-[inset_0_0_0_1px_var(--line2)] outline-none focus:shadow-[inset_0_0_0_1.5px_var(--acc)] aria-[invalid=true]:shadow-[inset_0_0_0_1.5px_var(--bad)]";

/** Paste in a reply the person sent on LinkedIn. Ctrl+Enter (Cmd+Enter) adds it, Escape cancels. */
function LinkedInReply({ candidateId, first, onAdded }: { candidateId: string; first: string; onAdded: () => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const boxId = useId();
  const hintId = useId();

  function start() {
    setOpen(true);
    setError(null);
    setDone(false);
    requestAnimationFrame(() => box.current?.focus());
  }

  function cancel() {
    setOpen(false);
    setBody("");
    setError(null);
    requestAnimationFrame(() => opener.current?.focus());
  }

  async function save() {
    if (busy) return;
    if (!body.trim()) {
      setError(`Paste what ${first} wrote on LinkedIn.`);
      box.current?.focus();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await cardStore.act(personKey(candidateId), "log_reply", { body });
      setOpen(false);
      setBody("");
      setDone(true);
      await onAdded();
    } catch (e) {
      setError(describeError(e, "The reply couldn't be added. Try again."));
    } finally {
      setBusy(false);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLFormElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      cancel();
    } else if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      void save();
    }
  }

  if (!open) {
    return (
      <div className="mt-5 flex flex-wrap items-center gap-x-3 gap-y-1.5 border-t border-line pt-3.5">
        <Button ref={opener} size="sm" variant="ghost" onClick={start}>
          <Icon name="linkedin" size={13} />
          Add a reply from LinkedIn
        </Button>
        {done ? (
          <p role="status" className="m-0 text-[13px] text-good">
            Added. Follow-ups to {first} have stopped, and Parley will read the reply shortly.
          </p>
        ) : (
          <span className="text-[12.5px] text-faint">Parley can't read LinkedIn, so paste in anything {first} sends you there.</span>
        )}
      </div>
    );
  }

  return (
    <form
      aria-label="Add a reply from LinkedIn"
      data-own-escape=""
      className="mt-5 rounded-[14px] border border-line bg-card px-4 pt-3 pb-3"
      onKeyDown={onKeyDown}
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <label htmlFor={boxId} className="mb-1 block text-[12.5px] font-medium text-faint">
        What {first} wrote on LinkedIn
      </label>
      <textarea
        id={boxId}
        ref={box}
        value={body}
        rows={Math.min(12, Math.max(3, body.split("\n").length + 1))}
        aria-invalid={error ? true : undefined}
        aria-describedby={hintId}
        onChange={(e) => setBody(e.target.value)}
        className={cx(replyField, "resize-y font-prose text-[15.5px] leading-[1.6]")}
      />
      {error ? (
        <p role="alert" className="m-0 mt-1 text-[12.5px] text-bad">
          {error}
        </p>
      ) : null}
      <div className="mt-2.5 flex flex-wrap items-center gap-2">
        <span id={hintId} className="mr-auto text-[12.5px] text-faint">
          Parley stops the follow-ups and drafts an answer for you to send on LinkedIn. Ctrl+Enter adds it, Esc cancels.
        </span>
        <Button size="sm" variant="ghost" disabled={busy} onClick={cancel}>
          Cancel
        </Button>
        <Button size="sm" variant="primary" type="submit" busy={busy}>
          {busy ? "Adding" : "Add reply"}
        </Button>
      </div>
    </form>
  );
}

function Letters({
  messages,
  first,
  name,
  candidateId,
  me,
}: {
  messages: Message[];
  first: string;
  name: string;
  candidateId: string;
  me: { name: string; email: string };
}) {
  const list = letters(messages);
  const empty = list.length === 0 && otherDrafts(messages, null).length === 0;

  if (empty) {
    return (
      <div className="pt-[10vh] text-center">
        <p className="m-0 font-prose text-[22px] leading-[1.3]">Nothing has gone to {first} yet.</p>
        <p className="mx-auto mt-2 mb-0 max-w-[46ch] text-[14px] text-mute">
          Parley drafts an intro after you approve someone, and it shows here once it's sent.
        </p>
      </div>
    );
  }

  return (
    <>
      <ol aria-label={`Messages with ${name}`} className="m-0 list-none p-0">
        {list.map((letter) => (
          <li key={letter.message.id}>
            {letter.switched ? (
              <div role="separator" className="mt-1.5 mb-3.5 flex items-center justify-center gap-1.5 text-xs text-faint">
                <Icon name={letter.channel === "linkedin" ? "linkedin" : "mail"} size={12} />
                {switchLabel(letter.channel)}
              </div>
            ) : null}
            <LetterView letter={letter} name={name} candidateId={candidateId} me={me} />
          </li>
        ))}
      </ol>
      <Waiting messages={messages} />
    </>
  );
}

function LetterView({ letter, name, candidateId, me }: { letter: Letter; name: string; candidateId: string; me: { name: string; email: string } }) {
  const them = letter.from === "them";
  const iso = letterTime(letter.message);
  const at = new Date(iso);
  const when = Number.isNaN(at.getTime()) ? "" : dayLabel(at) === "Today" ? timeLabel(at) : `${shortDate(iso)}, ${timeLabel(at)}`;
  const who = them ? name : me.name || "You";
  const channel = letter.channel === "linkedin" ? "LinkedIn" : "Email";
  return (
    <article
      aria-label={`${who}, ${channel}${when ? `, ${when}` : ""}`}
      data-letter={letter.from}
      className={cx("mb-3 rounded-[14px] border bg-card", them ? "border-line2" : "border-line")}
    >
      <div className="flex items-center gap-[9px] px-4 pt-[11px] pb-1 text-[13px]">
        <Avatar name={who} seed={them ? candidateId : me.email} size="sm" />
        <b className="font-semibold">{who}</b>
        {letter.note ? <span className="truncate text-xs text-faint max-sm:hidden">{letter.note}</span> : null}
        <span className="ml-auto inline-flex flex-none items-center gap-[5px] text-xs text-mute">
          <Icon name={letter.channel === "linkedin" ? "linkedin" : "mail"} size={12} />
          {channel}
        </span>
        {when ? <time className="flex-none font-mono text-xs text-faint">{when}</time> : null}
      </div>
      {letter.message.subject && letter.channel === "email" ? (
        <div className="pl-[49px] text-[12.5px] text-faint max-sm:pl-4">{letter.message.subject}</div>
      ) : null}
      <div className="px-4 pt-1 pb-3.5 pl-[49px] font-prose text-[15.5px] leading-[1.6] whitespace-pre-wrap max-sm:pl-4">{letter.message.body}</div>
    </article>
  );
}

/* ---------- the person panel ---------- */

function PersonDetails({ person }: { person: PersonData }) {
  const role = roleLine(person);
  return (
    <>
      <div className="flex items-center gap-3.5 pt-1.5 pb-1">
        <Avatar name={person.name} seed={person.id} size="lg" />
        <div className="min-w-0">
          <div className="font-medium">{person.title || "Candidate"}</div>
          <div className="text-[13px] text-mute">{[person.company, person.location, person.years ? `${Math.round(person.years)} yrs` : ""].filter(Boolean).join(" · ") || role}</div>
        </div>
      </div>
      <PanelSection title={person.searchTitle ? `Fit for ${person.searchTitle}` : "Fit"}>
        <div className="mb-2.5 flex items-center gap-3">
          {person.fit !== null ? (
            <>
              <b className="font-prose text-[32px] leading-none font-medium">{person.fit}</b>
              <span className="text-[13px] text-mute">of 100</span>
            </>
          ) : (
            <span className="text-[13px] text-mute">Not scored yet</span>
          )}
          <span className="ml-auto">
            <FitScore score={person.fit} />
          </span>
        </div>
        {person.verdicts.length ? (
          <ul className="m-0 list-none p-0">
            {person.verdicts.map((v, i) => (
              <li key={`${v.line}-${i}`} className="flex items-start gap-2 py-1 text-[13px]">
                <span className={v.result === "met" ? "text-good" : v.result === "partial" ? "text-warn" : v.result === "missed" ? "text-bad" : "text-faint"}>
                  <Icon name={v.result === "met" ? "check" : v.result === "partial" ? "clock" : v.result === "missed" ? "x" : "search"} size={14} stroke={2.2} />
                </span>
                <span>
                  <b className="font-medium">{v.line}</b> <span className="text-xs text-faint">{resultLabel(v.result)}</span>
                  {v.evidence ? (
                    <>
                      <br />
                      <span className="text-mute">{v.evidence}</span>
                    </>
                  ) : null}
                </span>
              </li>
            ))}
          </ul>
        ) : null}
      </PanelSection>
      <PanelSection title="Contact">
        <dl className="m-0 grid grid-cols-[88px_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-[13px]">
          <dt className="text-faint">Email</dt>
          <dd className="m-0 min-w-0">
            {person.reach.email ? (
              <>
                <span className="block truncate">{person.reach.email}</span>
                <span className="text-mute">{EMAIL_LABELS[person.reach.emailStatus]}</span>
              </>
            ) : (
              <span className="text-mute">Not found yet</span>
            )}
          </dd>
          <dt className="text-faint">LinkedIn</dt>
          <dd className="m-0">
            {person.reach.linkedin && person.reach.linkedin.startsWith("http") ? (
              <a href={person.reach.linkedin} target="_blank" rel="noreferrer noopener" className="text-acc underline underline-offset-[3px]">
                Open profile
              </a>
            ) : (
              <span className="text-mute">{person.reach.linkedin ? "Profile on file" : "No profile URL"}</span>
            )}
          </dd>
          <dt className="text-faint">Stage</dt>
          <dd className="m-0">{STAGE_LABELS[person.stage]}</dd>
          <dt className="text-faint">Source</dt>
          <dd className="m-0 text-mute">{originLabel(person.origin)}</dd>
        </dl>
      </PanelSection>
    </>
  );
}
