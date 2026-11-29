/* The person card (plan 5, d2's candidate sheet): one candidate's fit, the evidence for each
   rubric line, their career, how to reach them and where they came from, with Approve and Skip
   while the stage allows it. In the thread it sits in a card frame; in the candidate sheet the
   same component fills the sheet (CardPlacementContext).

   A person handed to the recruiter shows Mark done until they've dealt with it, which takes them
   off Needs you; the stage stays "Handed to you".

   Keyboard: in the sheet, A approves (or marks a hand-off done) and S skips from anywhere outside
   a text field. In a card frame (the thread, Needs you), the same keys work while the card has
   focus, and O or Enter opens the candidate sheet. */

import { useContext, useEffect, useId, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react";

import { openCandidate } from "@/lib/candidate";
import { describeError } from "@/lib/api/http";
import { isPlainKey, isTypingTarget } from "@/lib/keys";
import { Avatar } from "@/ui/Avatar";
import { Button, IconButton } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { FitScore } from "@/ui/FitScore";
import { Icon } from "@/ui/Icon";
import { Pill } from "@/ui/Pill";
import { cx } from "@/ui/cx";

import {
  EMAIL_LABELS,
  STAGE_LABELS,
  careerRange,
  originLabel,
  resultLabel,
  roleLine,
  stageNote,
  toPersonData,
  type PersonData,
  type Verdict,
} from "./people";
import { CardEventsContext, CardPlacementContext, type CardProps } from "./types";

type Verb = "approve" | "skip" | "undo" | "resolve";

const DONE: Record<Verb, (name: string) => string> = {
  approve: (name) => `Approved ${name}.`,
  skip: (name) => `Skipped ${name}.`,
  undo: (name) => `Moved ${name} back to waiting.`,
  resolve: (name) => `Marked done. ${name} stays handed to you and is off Needs you.`,
};

const FAILED: Record<Verb, string> = {
  approve: "This person couldn't be approved. Try again.",
  skip: "This person couldn't be skipped. Try again.",
  undo: "This person couldn't be moved back. Try again.",
  resolve: "This couldn't be marked done. Try again.",
};

export function PersonCard({ card, act }: CardProps) {
  const person = toPersonData(card.data, card.ref);
  const placement = useContext(CardPlacementContext);
  const events = useContext(CardEventsContext);
  const [busy, setBusy] = useState<Verb | null>(null);
  const [note, setNote] = useState<{ tone: "good" | "bad"; text: string } | null>(null);
  const canApprove = person.can.approve;
  const canSkip = person.can.skip;
  const canUndo = person.can.undo;
  const canResolve = person.can.resolve;
  const status = stageNote(person);

  async function run(verb: Verb) {
    setBusy(verb);
    setNote(null);
    try {
      await act(verb);
      setNote({ tone: "good", text: DONE[verb](person.name) });
    } catch (e) {
      setNote({ tone: "bad", text: describeError(e, FAILED[verb]) });
    } finally {
      setBusy(null);
    }
  }

  // In the sheet, A approves and S skips from anywhere outside a text field.
  const inSheet = placement.place === "sheet";
  useEffect(() => {
    if (!inSheet) return;
    function onKey(event: KeyboardEvent) {
      if (isTypingTarget(event.target) || busy) return;
      // A draft card in the sheet has its own keys.
      if (event.target instanceof Element && event.target.closest('[data-card="draft"]')) return;
      if (isPlainKey(event, "a") && canApprove) {
        event.preventDefault();
        void run("approve");
      } else if (isPlainKey(event, "a") && canResolve) {
        event.preventDefault();
        void run("resolve");
      } else if (isPlainKey(event, "s") && canSkip) {
        event.preventDefault();
        void run("skip");
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const actions =
    canApprove || canSkip || canUndo || canResolve ? (
      <>
        {canResolve ? (
          <Button
            variant="primary"
            size={inSheet ? "md" : "sm"}
            busy={busy === "resolve"}
            disabled={busy !== null}
            aria-keyshortcuts="A"
            title="Mark done (A)"
            onClick={() => void run("resolve")}
          >
            <Icon name="check" size={14} stroke={2.2} />
            {busy === "resolve" ? "Marking done" : "Mark done"}
          </Button>
        ) : null}
        {canApprove ? (
          <Button variant="primary" size={inSheet ? "md" : "sm"} busy={busy === "approve"} disabled={busy !== null} onClick={() => void run("approve")}>
            <Icon name="check" size={14} stroke={2.2} />
            {busy === "approve" ? "Approving" : "Approve"}
          </Button>
        ) : null}
        {canSkip ? (
          <Button size={inSheet ? "md" : "sm"} busy={busy === "skip"} disabled={busy !== null} onClick={() => void run("skip")}>
            Skip
          </Button>
        ) : null}
        {canUndo ? (
          <Button variant="ghost" size={inSheet ? "md" : "sm"} busy={busy === "undo"} disabled={busy !== null} onClick={() => void run("undo")}>
            Move back to waiting
          </Button>
        ) : null}
      </>
    ) : null;

  const noteLine = note ? (
    <p role={note.tone === "bad" ? "alert" : "status"} className={cx("m-0 text-[13px]", note.tone === "bad" ? "text-bad" : "text-good")}>
      {note.text}
    </p>
  ) : null;

  if (inSheet) {
    return (
      <div data-card="person" className="flex h-full min-h-0 flex-col">
        <header className="flex items-start gap-4 border-b border-line px-6 pt-[22px] pb-[18px] max-sm:px-4">
          <Avatar name={person.name} seed={person.id} size="lg" />
          <div className="min-w-0 flex-1">
            <h2 className="m-0 font-prose text-[26px] leading-[1.15] font-medium tracking-[-0.01em]">{person.name}</h2>
            <div className="mt-[3px] text-[14px] text-mute">{roleLine({ ...person, years: null, location: "" })}</div>
            <div className="mt-2.5 flex flex-wrap gap-1.5">
              {person.location ? <Pill>{person.location}</Pill> : null}
              {person.years !== null && person.years > 0 ? <Pill>{Math.round(person.years) === 1 ? "1 year" : `${Math.round(person.years)} years`}</Pill> : null}
              <Pill tone={status.need ? "need" : "neutral"}>{status.text}</Pill>
            </div>
          </div>
          <FitRing fit={person.fit} />
          {placement.onClose ? (
            <IconButton label="Close candidate" onClick={placement.onClose}>
              <Icon name="x" size={16} />
            </IconButton>
          ) : null}
        </header>
        <div className="min-h-0 flex-1 overflow-auto px-6 pt-1 pb-3 max-sm:px-4">
          <Details person={person} />
          {placement.extra}
        </div>
        <footer className="flex flex-wrap items-center gap-2 border-t border-line px-6 py-3.5 max-sm:px-4">
          {actions}
          <span className="ml-auto text-[12.5px] text-faint">
            {canApprove || canSkip ? (
              <>
                <Key>A</Key> approve <Key>S</Key> skip <Key>Esc</Key> close
              </>
            ) : canResolve ? (
              <>
                <Key>A</Key> mark done <Key>Esc</Key> close
              </>
            ) : (
              STAGE_LABELS[person.stage]
            )}
          </span>
          {noteLine ? <div className="basis-full">{noteLine}</div> : null}
        </footer>
      </div>
    );
  }

  function onCardKey(event: ReactKeyboardEvent<HTMLElement>) {
    if (busy || isTypingTarget(event.target)) return;
    // Only when the card itself has focus, so a button inside keeps its own keys.
    if (event.target !== event.currentTarget) return;
    if (isPlainKey(event.nativeEvent, "a") && canApprove) {
      event.preventDefault();
      event.stopPropagation();
      void run("approve");
    } else if (isPlainKey(event.nativeEvent, "a") && canResolve) {
      event.preventDefault();
      event.stopPropagation();
      void run("resolve");
    } else if (isPlainKey(event.nativeEvent, "s") && canSkip) {
      event.preventDefault();
      event.stopPropagation();
      void run("skip");
    } else if ((isPlainKey(event.nativeEvent, "o") || event.key === "Enter") && person.id) {
      event.preventDefault();
      (events.onOpenCandidate ?? openCandidate)(person.id);
    }
  }

  const shortcuts = [canApprove || canResolve ? "A" : null, canSkip ? "S" : null, "O"].filter(Boolean).join(" ");

  return (
    <Card
      need={status.need}
      label={`Candidate: ${person.name}`}
      data-card="person"
      tabIndex={0}
      aria-keyshortcuts={shortcuts}
      onKeyDown={onCardKey}
      className="outline-none focus-visible:ring-2 focus-visible:ring-acc"
    >
      <header className={cx("flex items-center gap-3 px-4 py-3", status.need && "bg-hl")}>
        <Avatar name={person.name} seed={person.id} />
        <div className="min-w-0 flex-1">
          <b className="block truncate text-[14px] font-semibold">{person.name}</b>
          <span className="block truncate text-[12.5px] text-mute">{roleLine(person)}</span>
        </div>
        <Pill tone={status.need ? "need" : "neutral"}>{status.text}</Pill>
        <FitScore score={person.fit} />
      </header>
      <div className="border-t border-line px-4 pb-1">
        <Details person={person} compact />
      </div>
      <footer className="flex flex-wrap items-center gap-2 border-t border-line py-2.5 pr-3 pl-4">
        <span className="mr-auto text-[12.5px] text-faint">{originLabel(person.origin)}</span>
        {actions}
        {noteLine ? <div className="basis-full">{noteLine}</div> : null}
      </footer>
    </Card>
  );
}

function Key({ children }: { children: ReactNode }) {
  return <kbd className="mx-0.5 rounded-[5px] border border-b-2 border-line2 bg-card px-[5px] font-ui text-[11px] text-faint">{children}</kbd>;
}

/** The fit as a ring with the number in it (d2's .ring). */
function FitRing({ fit }: { fit: number | null }) {
  const r = 28;
  const length = 2 * Math.PI * r;
  return (
    <div className="relative size-[68px] flex-none" role="img" aria-label={fit === null ? "Not scored yet" : `Fit ${fit} of 100`}>
      <svg viewBox="0 0 68 68" className="size-[68px]" aria-hidden="true">
        <circle cx="34" cy="34" r={r} fill="none" stroke="var(--soft2)" strokeWidth="5" />
        <circle
          cx="34"
          cy="34"
          r={r}
          fill="none"
          stroke="var(--acc)"
          strokeWidth="5"
          strokeLinecap="round"
          strokeDasharray={length}
          strokeDashoffset={length * (1 - (fit ?? 0) / 100)}
          transform="rotate(-90 34 34)"
        />
      </svg>
      <b aria-hidden="true" className="absolute inset-0 grid place-items-center pb-3 font-prose text-[22px] font-medium">
        {fit ?? "?"}
      </b>
      <small aria-hidden="true" className="absolute inset-x-0 bottom-[13px] text-center text-[10.5px] text-mute">
        {fit === null ? "not scored" : "fit"}
      </small>
    </div>
  );
}

function Section({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="border-t border-line py-4 first:border-t-0">
      <h3 className="m-0 mb-2.5 flex items-center gap-1.5 text-[12.5px] font-medium text-faint">
        <span id={id}>{title}</span>
        {aside ? <span className="ml-auto text-[11.5px] font-normal text-mute">{aside}</span> : null}
      </h3>
      {children}
    </section>
  );
}

const RESULT_STYLE: Record<NonNullable<Verdict["result"]> | "none", { icon: "check" | "clock" | "x" | "search"; className: string }> = {
  met: { icon: "check", className: "bg-[color-mix(in_srgb,var(--good)_14%,transparent)] text-good" },
  partial: { icon: "clock", className: "bg-[color-mix(in_srgb,var(--warn)_14%,transparent)] text-warn" },
  missed: { icon: "x", className: "bg-[color-mix(in_srgb,var(--bad)_14%,transparent)] text-bad" },
  none: { icon: "search", className: "bg-soft2 text-faint" },
};

function Details({ person, compact = false }: { person: PersonData; compact?: boolean }) {
  const why = person.reason || person.summary;
  return (
    <>
      {why && !compact ? (
        <Section title="Why Parley scored them this way">
          <p className="m-0 font-prose text-[16.5px] leading-[1.6]">{why}</p>
        </Section>
      ) : null}
      {compact && why ? <p className="mt-3 mb-0 font-prose text-[15.5px] leading-[1.55]">{why}</p> : null}
      <Section title="Evidence by rubric line" aside={person.line !== null ? `Fit line ${person.line}` : undefined}>
        {person.verdicts.length === 0 ? (
          <p className="m-0 text-[13px] text-faint">Not scored yet. Parley scores each person against the rubric when they're added.</p>
        ) : (
          <ul className="m-0 list-none p-0">
            {person.verdicts.map((v, i) => {
              const style = RESULT_STYLE[v.result ?? "none"];
              return (
                <li
                  key={`${v.line}-${i}`}
                  className={cx(
                    "grid items-center gap-2.5 border-t border-line py-2 text-[13.5px] first:border-t-0",
                    compact ? "grid-cols-[22px_minmax(0,1fr)_auto]" : "grid-cols-[22px_150px_minmax(0,1fr)_auto] max-sm:grid-cols-[22px_minmax(0,1fr)_auto]",
                  )}
                >
                  <span className={cx("grid size-5 place-items-center rounded-full", style.className)}>
                    <Icon name={style.icon} size={12} stroke={2.4} />
                  </span>
                  <b className="font-medium">{v.line}</b>
                  {compact ? null : <span className="text-mute max-sm:col-start-2 max-sm:row-start-2">{v.evidence || (v.result ? "No evidence in the profile." : "Not scored yet.")}</span>}
                  <span className="text-xs whitespace-nowrap text-faint">
                    {resultLabel(v.result)}
                    {v.weight !== null ? <span className="ml-1.5 font-mono">{v.weight}%</span> : null}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </Section>
      {!compact && person.career.length > 0 ? (
        <Section title="Career">
          <ol className="m-0 list-none p-0">
            {person.career.map((c, i) => (
              <li key={i} className="relative grid grid-cols-[104px_14px_minmax(0,1fr)] gap-2.5 pb-3.5">
                <time className="pt-0.5 font-mono text-xs text-faint">{careerRange(c)}</time>
                <i
                  aria-hidden="true"
                  className={cx(
                    "relative z-[1] mt-[5px] size-[9px] rounded-full border-2",
                    i === 0 ? "border-acc bg-acc" : "border-line2 bg-card",
                  )}
                />
                {i < person.career.length - 1 ? (
                  <span aria-hidden="true" className="absolute top-3.5 -bottom-0.5 left-[122px] w-px bg-line" />
                ) : null}
                <div>
                  <b className="font-medium">{[c.title, c.company].filter(Boolean).join(", ")}</b>
                  {c.detail ? <small className="mt-0.5 block text-[12.5px] text-mute">{c.detail}</small> : null}
                </div>
              </li>
            ))}
          </ol>
        </Section>
      ) : null}
      {!compact && person.skills.length > 0 ? (
        <Section title="Skills">
          <ul className="m-0 flex list-none flex-wrap gap-1.5 p-0">
            {person.skills.map((s) => (
              <li key={s} className="rounded-lg border border-line bg-card px-[9px] py-1 text-[12.5px]">
                {s}
              </li>
            ))}
          </ul>
        </Section>
      ) : null}
      <Section title="How to reach them">
        <div className={cx("grid gap-2", compact ? "grid-cols-2" : "grid-cols-3 max-sm:grid-cols-1")}>
          <ReachTile icon="mail" title="Email">
            {person.reach.email ? (
              <>
                <span className="block truncate text-ink">{person.reach.email}</span>
                {EMAIL_LABELS[person.reach.emailStatus]}
              </>
            ) : (
              "Not found yet. Parley looks for a work address after you approve."
            )}
          </ReachTile>
          <ReachTile icon="linkedin" title="LinkedIn">
            {person.reach.linkedin && person.reach.linkedin.startsWith("http") ? (
              <a href={person.reach.linkedin} target="_blank" rel="noreferrer noopener" className="text-acc underline underline-offset-[3px]">
                Open profile
              </a>
            ) : person.reach.linkedin ? (
              "Profile on file"
            ) : (
              "No profile URL"
            )}
          </ReachTile>
          {compact ? null : (
            <ReachTile icon="file" title="Source">
              {originLabel(person.origin)}
            </ReachTile>
          )}
        </div>
      </Section>
    </>
  );
}

function ReachTile({ icon, title, children }: { icon: "mail" | "linkedin" | "file"; title: string; children: ReactNode }) {
  return (
    <div className="min-w-0 rounded-[10px] border border-line px-3 py-2.5 text-[12.5px] text-mute">
      <b className="mb-[3px] flex items-center gap-1.5 text-[13px] font-semibold text-ink">
        <Icon name={icon} size={13} />
        {title}
      </b>
      {children}
    </div>
  );
}
