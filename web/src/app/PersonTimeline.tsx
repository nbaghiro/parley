/* Under the person in the sheet: what's waiting on the recruiter for them (the reply card for
   their latest reply while it needs them, and any drafts), the other searches they're in, one timeline of everything
   sent, received and scheduled across searches, and a way to add a reply they sent on LinkedIn,
   which Parley can't read. The person and the timeline are read again after any action and every
   few seconds while the sheet is open, so a send or a reply shows up without a reload. */

import { useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

import { ThreadCard } from "@/cards/registry";
import { STAGE_LABELS } from "@/cards/people";
import { CardEventsContext, type CardEvents } from "@/cards/types";
import { describeError } from "@/lib/api/http";
import { getPerson, getTimeline, type PersonDetail, type TimelineItem } from "@/lib/api/people";
import { cardKey } from "@/lib/api/conversation";
import { cardStore, useCard } from "@/lib/cards";
import { openCandidate } from "@/lib/candidate";
import { firstName } from "@/lib/format";
import {
    heldByPause,
    historyLine,
    historyWho,
    latestReply,
    statusLine,
    timeOf,
    waitingDrafts,
} from "@/lib/outreach";
import { useSession } from "@/lib/session";
import { Button } from "@/ui/Button";
import { inputClass } from "@/ui/Field";
import { Icon } from "@/ui/Icon";
import { cx } from "@/ui/cx";

const POLL_MS = 5000;

type State =
    | { status: "loading" }
    | { status: "ready"; person: PersonDetail; items: TimelineItem[] }
    | { status: "failed"; error: unknown };

function signature(items: readonly TimelineItem[]): string {
    return items.map((i) => `${i.message.id}:${i.message.status}`).join(",");
}

export function PersonTimeline({
    personId,
    candidateId,
    canLogReply,
    onLogReply,
}: {
    personId: string;
    candidateId: string;
    canLogReply: boolean;
    onLogReply: (body: string) => Promise<unknown>;
}) {
    const [state, setState] = useState<State>({ status: "loading" });
    // Only the newest read is applied, so a poll that started before an action can't undo it.
    const latest = useRef(0);
    const seen = useRef<string | null>(null);
    const accountPaused = Boolean(useSession().me?.user.paused_at);

    const load = useCallback(async () => {
        const request = ++latest.current;
        try {
            const [person, items] = await Promise.all([getPerson(personId), getTimeline(personId)]);
            if (request !== latest.current) return;
            const now = signature(items);
            // Something happened outside the sheet (a send, a reply read, an answer drafted): the
            // cards for this person may have moved with it.
            if (seen.current !== null && seen.current !== now) {
                cardStore.refresh(
                    (key) =>
                        key.startsWith("person:") ||
                        key.startsWith("draft:") ||
                        key.startsWith("reply:"),
                );
            }
            seen.current = now;
            setState({ status: "ready", person, items });
        } catch (error) {
            if (request === latest.current)
                setState((s) => (s.status === "ready" ? s : { status: "failed", error }));
        }
    }, [personId]);

    useEffect(() => {
        seen.current = null;
        load().catch(() => undefined);
        const timer = setInterval(() => {
            if (document.visibilityState === "visible") load().catch(() => undefined);
        }, POLL_MS);
        return () => {
            clearInterval(timer);
        };
    }, [load]);

    const parent = useContext(CardEventsContext);
    const events = useMemo<CardEvents>(
        () => ({
            ...parent,
            onActed: (card, verb) => {
                parent.onActed?.(card, verb);
                load().catch(() => undefined);
            },
        }),
        [parent, load],
    );

    if (state.status === "loading") {
        return (
            <section aria-label="Timeline" aria-busy="true" className="border-t border-line py-4">
                <h3 className="m-0 mb-2.5 text-[12.5px] font-medium text-faint">Timeline</h3>
                <div className="h-2.5 w-[52%] animate-pulse rounded-[5px] bg-soft2" />
            </section>
        );
    }
    if (state.status === "failed") {
        return (
            <section aria-label="Timeline" className="border-t border-line py-4">
                <div className="flex items-center gap-3">
                    <p role="alert" className="m-0 flex-1 text-[13px] text-mute">
                        {describeError(state.error, "This person's messages couldn't be loaded.")}
                    </p>
                    <Button
                        size="sm"
                        onClick={() => {
                            setState({ status: "loading" });
                            load().catch(() => undefined);
                        }}
                    >
                        Try again
                    </Button>
                </div>
            </section>
        );
    }

    const { person, items } = state;
    const first = firstName(person.name);
    const reply = latestReply(items.filter((i) => i.message.candidate_id === candidateId));
    const drafts = waitingDrafts(items).filter(
        (i) => i.message.candidate_id === candidateId && i.message.status !== "approved",
    );
    const others = person.candidates.filter((c) => c.candidate_id !== candidateId);
    const ordered = [...items].sort((a, b) => (timeOf(a.message) < timeOf(b.message) ? -1 : 1));
    const manySearches = person.candidates.length > 1;

    return (
        <CardEventsContext.Provider value={events}>
            {reply ? (
                <WaitingWithReply
                    key={reply.message.id}
                    replyRef={`message:${reply.message.id}`}
                    drafts={drafts}
                />
            ) : (
                <Waiting reply={null} drafts={drafts} />
            )}

            {others.length ? (
                <section aria-label="Other searches" className="border-t border-line py-4">
                    <h3 className="m-0 mb-2 text-[12.5px] font-medium text-faint">Also in</h3>
                    <ul className="m-0 list-none p-0">
                        {others.map((c) => (
                            <li
                                key={c.candidate_id}
                                className="flex items-center gap-2 border-t border-line py-2 text-[13.5px] first:border-t-0"
                            >
                                <button
                                    type="button"
                                    className="min-w-0 flex-1 cursor-pointer truncate border-0 bg-transparent p-0 text-left font-medium text-ink hover:underline"
                                    onClick={() => {
                                        openCandidate(c.candidate_id);
                                    }}
                                >
                                    {c.search_title}
                                </button>
                                <span className="text-[12.5px] text-mute">
                                    {STAGE_LABELS[c.stage]}
                                </span>
                                {c.next_step_line ? (
                                    <span className="max-w-[45%] truncate text-[12.5px] text-faint">
                                        {c.next_step_line}
                                    </span>
                                ) : null}
                            </li>
                        ))}
                    </ul>
                </section>
            ) : null}

            <section aria-label="Timeline" className="border-t border-line py-4">
                <h3 className="m-0 mb-1 text-[12.5px] font-medium text-faint">Timeline</h3>
                {ordered.length === 0 ? (
                    <p className="m-0 text-[13px] text-faint">
                        Nothing drafted or sent yet. Parley drafts an intro once they're approved.
                    </p>
                ) : (
                    <ol aria-label="Sent, received and scheduled" className="m-0 list-none p-0">
                        {ordered.map((i) => (
                            <TimelineRow
                                key={i.message.id}
                                item={i}
                                first={first}
                                showSearch={manySearches}
                                held={heldByPause(i.message, person.candidates, accountPaused)}
                            />
                        ))}
                    </ol>
                )}
                <LogReply allowed={canLogReply} name={first} onLogReply={onLogReply} />
            </section>
        </CardEventsContext.Provider>
    );
}

/** How often a reply Parley is still reading is read again, so it shows here once it's the
    recruiter's to act on. */
const READING_POLL_MS = 3000;

/** The latest reply waits on the recruiter only while it has an open decision, or Parley gave up
    reading it. Answered, handed-off, declined and closed replies are history, in the timeline.
    A reply acted on here stays until the sheet reloads, so its card can say what happened. */
function WaitingWithReply({ replyRef, drafts }: { replyRef: string; drafts: TimelineItem[] }) {
    const { state, retry } = useCard(cardKey("reply", replyRef));
    const card = state.status === "ready" && state.card.type === "reply" ? state.card : null;
    const reading = card?.state === "reading";
    const open =
        card !== null &&
        card.state === "open" &&
        (card.decision_id !== null || card.intent === null);
    const [shown, setShown] = useState(false);
    if (open && !shown) setShown(true);
    useEffect(() => {
        if (!reading) return;
        const timer = setInterval(() => {
            if (document.visibilityState === "visible") retry();
        }, READING_POLL_MS);
        return () => {
            clearInterval(timer);
        };
    }, [reading, retry]);
    return <Waiting reply={open || shown ? replyRef : null} drafts={drafts} />;
}

function Waiting({ reply, drafts }: { reply: string | null; drafts: TimelineItem[] }) {
    if (!reply && !drafts.length) return null;
    return (
        <section aria-label="Waiting on you" className="border-t border-line py-4">
            <h3 className="m-0 mb-1 text-[12.5px] font-medium text-faint">Waiting on you</h3>
            {reply ? <ThreadCard type="reply" cardRef={reply} /> : null}
            {drafts.map((d) => (
                <ThreadCard key={d.message.id} type="draft" cardRef={`message:${d.message.id}`} />
            ))}
        </section>
    );
}

function TimelineRow({
    item,
    first,
    showSearch,
    held,
}: {
    item: TimelineItem;
    first: string;
    showSearch: boolean;
    held: boolean;
}) {
    const [open, setOpen] = useState(false);
    const m = item.message;
    const pending = m.direction === "out" && m.status !== "sent";
    return (
        <li
            className="border-t border-line py-2 text-[13px] first:border-t-0"
            data-status={m.status}
        >
            <button
                type="button"
                aria-expanded={open}
                onClick={() => {
                    setOpen((v) => !v);
                }}
                className="grid w-full cursor-pointer grid-cols-[16px_52px_minmax(0,1fr)_auto] items-center gap-2 border-0 bg-transparent p-0 text-left text-ink"
            >
                <span className="text-faint">
                    <Icon name={m.channel === "linkedin" ? "linkedin" : "mail"} size={12} />
                </span>
                <b className="truncate font-medium">{historyWho(m, first)}</b>
                <span className={cx("truncate", pending ? "text-faint" : "text-mute")}>
                    {historyLine(m)}
                    {showSearch ? <span className="text-faint"> · {item.search_title}</span> : null}
                </span>
                <span
                    className={cx(
                        "font-mono text-xs whitespace-nowrap",
                        m.status === "failed" ? "text-bad" : "text-faint",
                    )}
                >
                    {statusLine(m, new Date(), held)}
                </span>
            </button>
            {open ? (
                <p className="m-0 mt-2 ml-6 font-prose text-[14.5px] leading-[1.55] whitespace-pre-wrap">
                    {m.body}
                </p>
            ) : null}
        </li>
    );
}

function LogReply({
    allowed,
    name,
    onLogReply,
}: {
    allowed: boolean;
    name: string;
    onLogReply: (body: string) => Promise<unknown>;
}) {
    const [open, setOpen] = useState(false);
    const [body, setBody] = useState("");
    const [busy, setBusy] = useState(false);
    const [note, setNote] = useState<{ tone: "good" | "bad"; text: string } | null>(null);

    async function submit() {
        if (!body.trim()) {
            setNote({ tone: "bad", text: "Paste what they wrote on LinkedIn." });
            return;
        }
        setBusy(true);
        setNote(null);
        try {
            await onLogReply(body.trim());
            setBody("");
            setOpen(false);
            setNote({
                tone: "good",
                text: "Added. Their follow-ups have stopped, and Parley is reading the reply.",
            });
        } catch (e) {
            setNote({
                tone: "bad",
                text: describeError(e, "The reply couldn't be added. Try again."),
            });
        } finally {
            setBusy(false);
        }
    }

    if (!allowed && !note) return null;
    return (
        <div className="mt-3">
            {!allowed ? null : open ? (
                <form
                    className="flex flex-col gap-2"
                    onSubmit={(e) => {
                        e.preventDefault();
                        submit().catch(() => undefined);
                    }}
                >
                    <label className="text-xs font-medium text-mute" htmlFor="log-reply">
                        What {name || "they"} wrote on LinkedIn
                    </label>
                    <textarea
                        id="log-reply"
                        rows={3}
                        autoFocus
                        value={body}
                        onChange={(e) => {
                            setBody(e.target.value);
                        }}
                        className={cx(inputClass, "resize-y py-[7px] text-[13.5px]")}
                    />
                    <div className="flex justify-end gap-2">
                        <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => {
                                setOpen(false);
                            }}
                            disabled={busy}
                        >
                            Cancel
                        </Button>
                        <Button variant="primary" size="sm" type="submit" busy={busy}>
                            Add reply
                        </Button>
                    </div>
                </form>
            ) : (
                <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => {
                        setOpen(true);
                    }}
                >
                    <Icon name="linkedin" size={13} />
                    Add a reply from LinkedIn
                </Button>
            )}
            {note ? (
                <p
                    role={note.tone === "bad" ? "alert" : "status"}
                    className={cx(
                        "m-0 mt-1.5 text-[12.5px]",
                        note.tone === "bad" ? "text-bad" : "text-good",
                    )}
                >
                    {note.text}
                </p>
            ) : null}
        </div>
    );
}
