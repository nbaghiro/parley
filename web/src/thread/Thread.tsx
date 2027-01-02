/* The thread (d2): day dividers, the recruiter's bubbles on the right, and Parley's turns with
   the mark, the time, prose and cards. What Parley posts on its own (a sourcing round, a
   hand-off, a proposal) is an update: it's marked as one and set apart from replies. */

import { useState, type ReactNode } from "react";

import { FileChip } from "@/cards/FileCard";
import { ThreadCard } from "@/cards/registry";
import type { CardRef, Turn, Upload } from "@/lib/api/conversation";
import { firstName } from "@/lib/format";
import { Button } from "@/ui/Button";
import { Mark } from "@/ui/Mark";

import { groupByDay, timeLabel } from "./days";
import { Prose } from "./Prose";
import type { Outgoing, StreamingReply } from "./useConversation";

function DayDivider({ label }: { label: string }) {
    return (
        <div
            role="separator"
            aria-label={label}
            className="mt-5 mb-3 flex justify-center text-xs text-faint"
        >
            {label}
        </div>
    );
}

function ParleyMessage({
    time,
    text,
    cards,
    children,
    update = false,
    busy = false,
    settled = false,
    streaming = false,
}: {
    time?: string;
    text: string;
    cards: CardRef[];
    children?: ReactNode;
    /** Posted by Parley on its own, not a reply to the recruiter. */
    update?: boolean;
    busy?: boolean;
    /** The stored turn of a reply that just streamed in: it's already on screen, so it doesn't
      fade in again. */
    settled?: boolean;
    /** The reply streaming in: each card fades up as the reveal reaches it. It has the stored
      turn's key and place, so its cards and what the recruiter did in them carry over. */
    streaming?: boolean;
}) {
    const rise = settled ? "" : " animate-rise";
    return (
        <article
            aria-label={update ? "Parley, update" : "Parley"}
            aria-busy={busy || undefined}
            className={update ? `mb-7${rise} border-l-2 border-line2 pl-3.5` : `mb-7${rise}`}
            data-speaker="parley"
            data-kind={update ? "update" : "message"}
        >
            <div className="app-who mb-1.5 flex items-center gap-2 text-[13px]">
                <Mark size={20} fg="var(--ink)" />
                <b className="font-semibold">Parley</b>
                {update ? <span className="text-mute">Update</span> : null}
                {time ? <time className="ml-auto font-mono text-xs text-faint">{time}</time> : null}
            </div>
            {text ? (
                update ? (
                    <div className="text-mute">
                        <Prose text={text} />
                    </div>
                ) : (
                    <Prose text={text} />
                )
            ) : null}
            {cards.map((c) => (
                <div key={`${c.type}:${c.ref}`} className={streaming ? "animate-rise" : undefined}>
                    <ThreadCard type={c.type} cardRef={c.ref} />
                </div>
            ))}
            {children}
        </article>
    );
}

function RecruiterBubble({
    name,
    time,
    text,
    files = [],
    fileCards = [],
    pending = false,
    settled = false,
}: {
    name: string;
    time: string;
    text: string;
    files?: Upload[];
    fileCards?: CardRef[];
    pending?: boolean;
    /** The stored turn of the message that was just on screen as sending: no second fade. */
    settled?: boolean;
}) {
    return (
        <article
            aria-label={`${name}, you`}
            className={`mb-7 flex flex-col items-end${settled ? "" : " animate-rise"}`}
            data-speaker="you"
        >
            {text ? (
                <div className="app-bubble max-w-[80%] rounded-[18px_18px_6px_18px] bg-soft px-[15px] py-2.5 text-[14.5px] leading-[1.55] whitespace-pre-wrap max-md:max-w-[92%]">
                    {text}
                </div>
            ) : null}
            {files.map((f) => (
                <FileChip
                    key={f.key}
                    name={f.name}
                    pages={f.pages}
                    text={f.text}
                    className="w-full max-w-[80%]"
                />
            ))}
            {fileCards.map((c) => (
                <div key={`${c.type}:${c.ref}`} className="w-full max-w-[80%]">
                    <ThreadCard type={c.type} cardRef={c.ref} />
                </div>
            ))}
            <div className="mt-1 font-mono text-xs text-faint">
                {name}
                {time ? ` · ${time}` : ""}
                {pending ? " · Sending" : ""}
            </div>
        </article>
    );
}

function Typing({ label }: { label: string | null }) {
    return (
        <div role="status" className="flex items-center gap-2">
            <span className="inline-flex gap-1 py-1.5" aria-hidden="true">
                {[0, 1, 2].map((i) => (
                    <i
                        key={i}
                        className="size-1.5 animate-pulse rounded-full bg-faint"
                        style={{ animationDelay: `${String(i * 200)}ms` }}
                    />
                ))}
            </span>
            <span className="text-[13px] text-faint">{label ?? "Parley is writing"}</span>
        </div>
    );
}

type Item = { created_at: string } & (
    | { kind: "turn"; turn: Turn }
    | { kind: "outgoing"; outgoing: Outgoing }
    | { kind: "reply"; reply: StreamingReply }
);

interface ThreadProps {
    turns: Turn[];
    recruiterName: string;
    outgoing: Outgoing | null;
    reply: StreamingReply | null;
    sending: boolean;
    hasEarlier: boolean;
    loadingEarlier: boolean;
    earlierError: string | null;
    onLoadEarlier: () => void;
    now?: Date;
}

export function Thread({
    turns,
    recruiterName,
    outgoing,
    reply,
    sending,
    hasEarlier,
    loadingEarlier,
    earlierError,
    onLoadEarlier,
    now = new Date(),
}: ThreadProps) {
    const items: Item[] = turns.map((turn) => ({
        kind: "turn",
        turn,
        created_at: turn.created_at,
    }));
    if (outgoing) items.push({ kind: "outgoing", outgoing, created_at: outgoing.at });
    if (reply && !turns.some((t) => t.id === reply.id)) {
        const at = outgoing?.at ?? turns[turns.length - 1]?.created_at ?? now.toISOString();
        items.push({ kind: "reply", reply, created_at: at });
    }
    // The message being sent and the reply streaming in sit in the day they belong to, and the
    // reply is keyed by its turn's id, so the stored turn takes over the same element.
    const groups = groupByDay(items, now);
    // The message being sent and the reply streaming in are replaced by their stored turns once
    // the thread is read again. Those turns are already on screen, so they don't fade in twice.
    const [live, setLive] = useState<{ reply: string | null; sent: string | null }>({
        reply: null,
        sent: null,
    });
    const replyId = reply?.id ?? null;
    const sentBody = outgoing?.body ?? null;
    if (
        (replyId !== null && replyId !== live.reply) ||
        (sentBody !== null && sentBody !== live.sent)
    ) {
        setLive({ reply: replyId ?? live.reply, sent: sentBody ?? live.sent });
    }
    const lastSent = [...turns].reverse().find((t) => t.speaker === "you")?.id;
    const first = firstName(recruiterName) || "You";

    return (
        <div role="log" aria-label="Conversation" aria-live="polite" aria-relevant="additions">
            {hasEarlier ? (
                <div className="mb-2 flex flex-col items-center gap-1.5">
                    <Button variant="ghost" size="sm" busy={loadingEarlier} onClick={onLoadEarlier}>
                        {loadingEarlier ? "Loading earlier messages" : "Show earlier messages"}
                    </Button>
                    {earlierError ? (
                        <p role="alert" className="m-0 text-[12.5px] text-bad">
                            {earlierError}
                        </p>
                    ) : null}
                </div>
            ) : null}
            {groups.map((group) => (
                <section key={group.key} aria-label={group.label}>
                    <DayDivider label={group.label} />
                    {group.items.map((item) => {
                        if (item.kind === "outgoing")
                            return (
                                <RecruiterBubble
                                    key="outgoing"
                                    name={first}
                                    time={timeLabel(new Date(item.outgoing.at))}
                                    text={item.outgoing.body}
                                    files={item.outgoing.files}
                                    pending={sending}
                                />
                            );
                        if (item.kind === "reply") {
                            const r = item.reply;
                            return (
                                <ParleyMessage
                                    key={r.id ?? "reply"}
                                    text={r.text}
                                    cards={r.cards}
                                    busy={sending}
                                    streaming
                                >
                                    {sending && !r.error && (r.status || !r.text) ? (
                                        <Typing label={r.status} />
                                    ) : null}
                                    {r.error ? (
                                        <p
                                            role="alert"
                                            className="mt-2 mb-0 rounded-[10px] border border-line bg-soft px-3 py-2.5 text-[13.5px] text-mute"
                                        >
                                            {r.error}
                                        </p>
                                    ) : null}
                                </ParleyMessage>
                            );
                        }
                        const m = item.turn;
                        const time = timeLabel(new Date(m.created_at));
                        if (m.speaker === "you") {
                            const fileCards = m.cards.filter((c) => c.type === "file");
                            const settled = m.id === lastSent && m.body === live.sent;
                            return (
                                <RecruiterBubble
                                    key={m.id}
                                    name={first}
                                    time={time}
                                    text={m.body}
                                    fileCards={fileCards}
                                    settled={settled}
                                />
                            );
                        }
                        return (
                            <ParleyMessage
                                key={m.id}
                                time={time}
                                text={m.body}
                                cards={m.cards}
                                update={m.kind === "update"}
                                settled={m.id === live.reply}
                            />
                        );
                    })}
                </section>
            ))}
        </div>
    );
}
