/* The thread (plan 3.3, d2): day dividers, the recruiter's bubbles on the right, and Parley's
   messages with the mark, the role in small type, the time, prose and cards. */

import type { ReactNode } from "react";

import { FileChip } from "@/cards/FileCard";
import { ThreadCard } from "@/cards/registry";
import type { CardRef, Message, Upload } from "@/lib/api/conversation";
import { Button } from "@/ui/Button";
import { MarkTile } from "@/ui/Mark";

import { groupByDay, timeLabel } from "./days";
import { Prose } from "./Prose";
import { roleLabel } from "./days";
import type { Outgoing, StreamingReply } from "./useConversation";


export function DayDivider({ label }: { label: string }) {
  return (
    <div role="separator" aria-label={label} className="mt-5 mb-3 flex justify-center text-xs text-faint">
      {label}
    </div>
  );
}

export function ParleyMessage({
  speaker,
  time,
  text,
  cards,
  children,
  busy = false,
}: {
  speaker: string;
  time?: string;
  text: string;
  cards: CardRef[];
  children?: ReactNode;
  busy?: boolean;
}) {
  const role = roleLabel(speaker);
  return (
    <article aria-label={`Parley${role ? `, ${role}` : ""}`} aria-busy={busy || undefined} className="mb-7 animate-rise" data-speaker={speaker}>
      <div className="mb-1.5 flex items-center gap-2 text-[13px]">
        <MarkTile size={22} markSize={14} />
        <b className="font-semibold">Parley</b>
        {role ? <span className="text-mute">{role}</span> : null}
        {time ? <time className="ml-auto font-mono text-xs text-faint">{time}</time> : null}
      </div>
      {text ? <Prose text={text} /> : null}
      {cards.map((c) => (
        <ThreadCard key={`${c.type}:${c.ref}`} type={c.type} cardRef={c.ref} />
      ))}
      {children}
    </article>
  );
}

export function RecruiterBubble({
  name,
  time,
  text,
  files = [],
  fileCards = [],
  pending = false,
}: {
  name: string;
  time: string;
  text: string;
  files?: Upload[];
  fileCards?: CardRef[];
  pending?: boolean;
}) {
  return (
    <article aria-label={`${name}, you`} className="mb-7 flex animate-rise flex-col items-end" data-speaker="user">
      {text ? (
        <div className="max-w-[80%] rounded-[18px_18px_6px_18px] bg-soft px-[15px] py-2.5 text-[14.5px] leading-[1.55] whitespace-pre-wrap max-md:max-w-[92%]">
          {text}
        </div>
      ) : null}
      {files.map((f) => (
        <FileChip key={f.key} name={f.name} pages={f.pages} text={f.text} className="w-full max-w-[80%]" />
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

export function Typing({ label }: { label: string | null }) {
  return (
    <div role="status" className="flex items-center gap-2">
      <span className="inline-flex gap-1 py-1.5" aria-hidden="true">
        {[0, 1, 2].map((i) => (
          <i key={i} className="size-1.5 animate-pulse rounded-full bg-faint" style={{ animationDelay: `${i * 200}ms` }} />
        ))}
      </span>
      <span className="text-[13px] text-faint">{label ?? "Parley is writing"}</span>
    </div>
  );
}

type ThreadProps = {
  messages: Message[];
  recruiterName: string;
  outgoing: Outgoing | null;
  reply: StreamingReply | null;
  sending: boolean;
  hasEarlier: boolean;
  loadingEarlier: boolean;
  earlierError: string | null;
  onLoadEarlier: () => void;
  now?: Date;
};

export function Thread({
  messages,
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
  const groups = groupByDay(messages, now);
  const first = recruiterName.trim().split(/\s+/)[0] || "You";
  const lastDay = groups[groups.length - 1]?.label;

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
          {group.items.map((m) => {
            const time = timeLabel(new Date(m.created_at));
            if (m.speaker === "user") {
              const fileCards = m.cards.filter((c) => c.type === "file");
              return <RecruiterBubble key={m.id} name={first} time={time} text={m.body} fileCards={fileCards} />;
            }
            return <ParleyMessage key={m.id} speaker={m.speaker} time={time} text={m.body} cards={m.cards} />;
          })}
        </section>
      ))}
      {outgoing ? (
        <>
          {lastDay !== "Today" ? <DayDivider label="Today" /> : null}
          <RecruiterBubble name={first} time={timeLabel(new Date(outgoing.at))} text={outgoing.body} files={outgoing.files} pending={sending} />
        </>
      ) : null}
      {reply ? (
        <ParleyMessage speaker={reply.speaker} text={reply.text} cards={reply.cards} busy={sending}>
          {sending && !reply.error && (reply.status || !reply.text) ? <Typing label={reply.status} /> : null}
          {reply.error && !reply.noticed ? (
            <p role="alert" className="mt-2 mb-0 rounded-[10px] border border-line bg-soft px-3 py-2.5 text-[13.5px] text-mute">
              {reply.error}
            </p>
          ) : null}
        </ParleyMessage>
      ) : null}
    </div>
  );
}
