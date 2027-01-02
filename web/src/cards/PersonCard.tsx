/* The person card (d2's candidate sheet): one person in one search, with the next-step line
   ("Follow-up 2 to Priya sends Thu 9:00 AM unless Priya replies") and its controls (Pause or Resume, Send
   now, Cancel during the grace period, Edit, Take over), their fit and the evidence for each
   rubric line, their career, how to reach them and where they came from, with Approve and Skip
   while the stage allows it. In the thread it sits in a card frame; in the person sheet the same
   component fills the sheet (CardPlacementContext).

   A person handed to the recruiter shows Mark done until they've dealt with it, which takes them
   off Needs you; the stage stays "Handed to you".

   Keyboard: in the sheet, A approves (or marks a hand-off done) and S skips from anywhere outside
   a text field. In a card frame (the thread, Needs you), the same keys work while the card has
   focus, and O or Enter opens the candidate sheet. */

import {
    useContext,
    useEffect,
    useId,
    useState,
    type KeyboardEvent as ReactKeyboardEvent,
    type ReactNode,
} from "react";

import { ThreadCard } from "./registry";

import type { CardOf } from "@/lib/api/conversation";
import { describeError } from "@/lib/api/http";
import { openCandidate } from "@/lib/candidate";
import { isPlainKey, isTypingTarget } from "@/lib/keys";
import { pausedLine } from "@/lib/peopleView";
import { Avatar } from "@/ui/Avatar";
import { Button, IconButton } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { FitScore } from "@/ui/FitScore";
import { Icon } from "@/ui/Icon";
import { Pill } from "@/ui/Pill";
import { cx } from "@/ui/cx";

import {
    DO_NOT_CONTACT_LABELS,
    EMAIL_LABELS,
    STAGE_LABELS,
    addressKind,
    careerRange,
    originLabel,
    resultLabel,
    roleLine,
    stageNote,
} from "./people";
import { rubricShares } from "./plan";
import { CardEventsContext, CardPlacementContext, type CardProps } from "./types";

type Verb =
    | "approve"
    | "skip"
    | "undo"
    | "resolve"
    | "pause"
    | "resume"
    | "send_now"
    | "cancel"
    | "take_over";

const DONE: Record<Verb, (name: string) => string> = {
    approve: (name) => `Approved ${name}.`,
    skip: (name) => `Skipped ${name}.`,
    undo: (name) => `Moved ${name} back to waiting.`,
    resolve: (name) => `Marked handled. ${name} is off Needs you.`,
    pause: (name) => `Paused. Nothing goes to ${name} until you resume.`,
    resume: (name) => `Resumed. ${name}'s next step runs on schedule.`,
    send_now: () => "Sending now.",
    cancel: () => "Cancelled. The message is back to a draft for you to approve or discard.",
    take_over: (name) => `You've taken over. Parley won't write to ${name} again in this search.`,
};

const FAILED: Record<Verb, string> = {
    approve: "This person couldn't be approved. Try again.",
    skip: "This person couldn't be skipped. Try again.",
    undo: "This person couldn't be moved back. Try again.",
    resolve: "This couldn't be marked handled. Try again.",
    pause: "This person couldn't be paused. Try again.",
    resume: "This person couldn't be resumed. Try again.",
    send_now: "The message couldn't be sent now. Try again.",
    cancel: "The send couldn't be cancelled. Try again.",
    take_over: "This conversation couldn't be handed to you. Try again.",
};

type Person = CardOf<"person">;

export function PersonCard({ card: person, act }: CardProps<Person>) {
    const placement = useContext(CardPlacementContext);
    const events = useContext(CardEventsContext);
    const [busy, setBusy] = useState<Verb | null>(null);
    const [note, setNote] = useState<{ tone: "good" | "bad"; text: string } | null>(null);
    const canApprove = person.can_approve;
    const canSkip = person.can_skip;
    const canUndo = person.can_undo;
    const canResolve = person.can_resolve;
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
            // A draft or reply card in the sheet has its own keys.
            if (
                event.target instanceof Element &&
                event.target.closest('[data-card="draft"], [data-card="reply"]')
            )
                return;
            if (isPlainKey(event, "a") && canApprove) {
                event.preventDefault();
                run("approve").catch(() => undefined);
            } else if (isPlainKey(event, "a") && canResolve) {
                event.preventDefault();
                run("resolve").catch(() => undefined);
            } else if (isPlainKey(event, "s") && canSkip) {
                event.preventDefault();
                run("skip").catch(() => undefined);
            }
        }
        window.addEventListener("keydown", onKey);
        return () => {
            window.removeEventListener("keydown", onKey);
        };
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
                        title="Mark handled (A)"
                        onClick={() => {
                            run("resolve").catch(() => undefined);
                        }}
                    >
                        <Icon name="check" size={14} stroke={2.2} />
                        {busy === "resolve" ? "Marking handled" : "Mark handled"}
                    </Button>
                ) : null}
                {canApprove ? (
                    <Button
                        variant="primary"
                        size={inSheet ? "md" : "sm"}
                        busy={busy === "approve"}
                        disabled={busy !== null}
                        onClick={() => {
                            run("approve").catch(() => undefined);
                        }}
                    >
                        <Icon name="check" size={14} stroke={2.2} />
                        {busy === "approve" ? "Approving" : "Approve"}
                    </Button>
                ) : null}
                {canSkip ? (
                    <Button
                        size={inSheet ? "md" : "sm"}
                        busy={busy === "skip"}
                        disabled={busy !== null}
                        onClick={() => {
                            run("skip").catch(() => undefined);
                        }}
                    >
                        Skip
                    </Button>
                ) : null}
                {canUndo ? (
                    <Button
                        variant="ghost"
                        size={inSheet ? "md" : "sm"}
                        busy={busy === "undo"}
                        disabled={busy !== null}
                        onClick={() => {
                            run("undo").catch(() => undefined);
                        }}
                    >
                        Move back to waiting
                    </Button>
                ) : null}
            </>
        ) : null;

    const noteLine = note ? (
        <p
            role={note.tone === "bad" ? "alert" : "status"}
            className={cx("m-0 text-[13px]", note.tone === "bad" ? "text-bad" : "text-good")}
        >
            {note.text}
        </p>
    ) : null;

    if (inSheet) {
        return (
            <div data-card="person" className="flex h-full min-h-0 flex-col">
                <header className="flex items-start gap-4 border-b border-line px-6 pt-[22px] pb-[18px] max-sm:px-4">
                    <Avatar name={person.name} seed={person.candidate_id} size="lg" />
                    <div className="min-w-0 flex-1">
                        <h2 className="m-0 font-prose text-[26px] leading-[1.15] font-medium tracking-[-0.01em]">
                            {person.name}
                        </h2>
                        <div className="mt-[3px] text-[14px] text-mute">
                            {roleLine({ ...person.profile, years: null, location: "" })}
                        </div>
                        <div className="mt-2.5 flex flex-wrap gap-1.5">
                            {person.profile.location ? (
                                <Pill>{person.profile.location}</Pill>
                            ) : null}
                            {person.profile.years !== null && person.profile.years > 0 ? (
                                <Pill>{yearsPill(person.profile.years)}</Pill>
                            ) : null}
                            <Pill tone={status.need ? "need" : "neutral"}>{status.text}</Pill>
                        </div>
                    </div>
                    <FitRing fit={person.fit} />
                    {placement.onClose ? (
                        <IconButton label="Close the sheet" onClick={placement.onClose}>
                            <Icon name="x" size={16} />
                        </IconButton>
                    ) : null}
                </header>
                <NextStepBar person={person} busy={busy} run={run} sheet />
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
                                <Key>A</Key> mark handled <Key>Esc</Key> close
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
            run("approve").catch(() => undefined);
        } else if (isPlainKey(event.nativeEvent, "a") && canResolve) {
            event.preventDefault();
            event.stopPropagation();
            run("resolve").catch(() => undefined);
        } else if (isPlainKey(event.nativeEvent, "s") && canSkip) {
            event.preventDefault();
            event.stopPropagation();
            run("skip").catch(() => undefined);
        } else if (isPlainKey(event.nativeEvent, "o") || event.key === "Enter") {
            event.preventDefault();
            (events.onOpenCandidate ?? openCandidate)(person.candidate_id);
        }
    }

    const shortcuts = [canApprove || canResolve ? "A" : null, canSkip ? "S" : null, "O"]
        .filter(Boolean)
        .join(" ");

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
            <header
                className={cx(
                    "flex items-center gap-3 px-4 py-3 max-sm:flex-wrap",
                    status.need && "bg-hl",
                )}
            >
                <Avatar name={person.name} seed={person.candidate_id} />
                <div className="min-w-0 flex-1">
                    <b className="block truncate text-[14px] font-semibold">{person.name}</b>
                    <span className="block truncate text-[12.5px] text-mute">
                        {roleLine(person.profile)}
                    </span>
                </div>
                <span className="max-sm:order-last max-sm:w-full max-sm:pl-[42px]">
                    <Pill tone={status.need ? "need" : "neutral"}>{status.text}</Pill>
                </span>
                <FitScore score={person.fit} />
            </header>
            <NextStepBar person={person} busy={busy} run={run} />
            <div className="border-t border-line px-4 pb-1">
                <Details person={person} compact />
            </div>
            <footer className="flex flex-wrap items-center gap-2 border-t border-line py-2.5 pr-3 pl-4">
                <span className="mr-auto text-[12.5px] text-faint">
                    {originLabel(person.origin)}
                </span>
                {actions}
                {noteLine ? <div className="basis-full">{noteLine}</div> : null}
            </footer>
        </Card>
    );
}

/** "Follow-up 2 to Priya sends Thu 9:00 AM unless Priya replies", with what the recruiter can do about it. */
function NextStepBar({
    person,
    busy,
    run,
    sheet = false,
}: {
    person: Person;
    busy: Verb | null;
    run: (verb: Verb) => Promise<void>;
    sheet?: boolean;
}) {
    const [editing, setEditing] = useState(false);
    const blocked = person.do_not_contact ? DO_NOT_CONTACT_LABELS[person.do_not_contact] : "";
    const line =
        blocked ||
        (person.paused
            ? pausedLine(person.next_step_line, "Paused. Nothing runs until you resume.")
            : person.next_step_line);
    const kind = person.next_step?.kind;
    const controls =
        person.can_pause ||
        person.can_resume ||
        person.can_send_now ||
        person.can_cancel ||
        person.can_take_over ||
        (sheet && person.waiting_message_id);
    if (!line && !controls && !person.handoff_why) return null;
    const go = (verb: Verb) => () => {
        run(verb).catch(() => undefined);
    };
    return (
        <div
            data-testid="next-step"
            className={cx(
                "border-t border-line bg-soft",
                sheet ? "border-t-0 border-b px-6 py-3 max-sm:px-4" : "px-4 py-2.5",
            )}
        >
            <div className="flex flex-wrap items-center gap-2">
                <Icon
                    name={
                        person.paused
                            ? "pause"
                            : kind === "send"
                              ? "send"
                              : kind === "wait_you"
                                ? "inbox"
                                : "clock"
                    }
                    size={14}
                />
                <span className="min-w-[12rem] flex-1 text-[13.5px]">
                    {line ||
                        (person.handoff_why
                            ? "Waiting for you to reply or mark it handled."
                            : "Nothing is planned.")}
                </span>
                <span className="flex flex-wrap items-center gap-1.5">
                    {person.can_pause ? (
                        <Button
                            size="sm"
                            variant="ghost"
                            busy={busy === "pause"}
                            disabled={busy !== null}
                            onClick={go("pause")}
                        >
                            <Icon name="pause" size={12} />
                            Pause
                        </Button>
                    ) : null}
                    {person.can_resume ? (
                        <Button
                            size="sm"
                            busy={busy === "resume"}
                            disabled={busy !== null}
                            onClick={go("resume")}
                        >
                            <Icon name="play" size={12} />
                            Resume
                        </Button>
                    ) : null}
                    {sheet && person.waiting_message_id ? (
                        <Button
                            size="sm"
                            variant="ghost"
                            aria-expanded={editing}
                            disabled={busy !== null}
                            onClick={() => {
                                setEditing((v) => !v);
                            }}
                        >
                            <Icon name="edit" size={12} />
                            {editing ? "Close" : "Edit"}
                        </Button>
                    ) : null}
                    {person.can_cancel ? (
                        <Button
                            size="sm"
                            variant="ghost"
                            busy={busy === "cancel"}
                            disabled={busy !== null}
                            onClick={go("cancel")}
                        >
                            Cancel
                        </Button>
                    ) : null}
                    {person.can_send_now ? (
                        <Button
                            size="sm"
                            busy={busy === "send_now"}
                            disabled={busy !== null}
                            onClick={go("send_now")}
                        >
                            <Icon name="send" size={12} />
                            Send now
                        </Button>
                    ) : null}
                    {person.can_take_over ? (
                        <Button
                            size="sm"
                            variant="ghost"
                            busy={busy === "take_over"}
                            disabled={busy !== null}
                            onClick={go("take_over")}
                        >
                            Take over
                        </Button>
                    ) : null}
                </span>
            </div>
            {person.handoff_why ? (
                <p className="m-0 mt-1.5 text-[12.5px] text-mute">
                    Handed over: {person.handoff_why}
                </p>
            ) : null}
            {sheet && editing && person.waiting_message_id ? (
                <div className="[&>section]:mt-2.5">
                    <ThreadCard type="draft" cardRef={`message:${person.waiting_message_id}`} />
                </div>
            ) : null}
        </div>
    );
}

function yearsPill(years: number): string {
    const n = Math.round(years);
    return n === 1 ? "1 year" : `${String(n)} years`;
}

function Key({ children }: { children: ReactNode }) {
    return (
        <kbd className="mx-0.5 rounded-[5px] border border-b-2 border-line2 bg-card px-[5px] font-ui text-[11px] text-faint">
            {children}
        </kbd>
    );
}

/** The fit as a ring with the number in it (d2's .ring). */
function FitRing({ fit }: { fit: number | null }) {
    const r = 28;
    const length = 2 * Math.PI * r;
    return (
        <div
            className="relative size-[68px] flex-none"
            role="img"
            aria-label={fit === null ? "Not scored yet" : `Fit ${String(fit)} of 100`}
        >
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
            <b
                aria-hidden="true"
                className="absolute inset-0 grid place-items-center pb-3 font-prose text-[22px] font-medium"
            >
                {fit ?? "?"}
            </b>
            <small
                aria-hidden="true"
                className="absolute inset-x-0 bottom-[13px] text-center text-[10.5px] text-mute"
            >
                {fit === null ? "not scored" : "fit"}
            </small>
        </div>
    );
}

function Section({
    title,
    aside,
    children,
}: {
    title: string;
    aside?: ReactNode;
    children: ReactNode;
}) {
    const id = useId();
    return (
        <section aria-labelledby={id} className="border-t border-line py-4 first:border-t-0">
            <h3 className="m-0 mb-2.5 flex items-center gap-1.5 text-[12.5px] font-medium text-faint">
                <span id={id}>{title}</span>
                {aside ? (
                    <span className="ml-auto text-[11.5px] font-normal text-mute">{aside}</span>
                ) : null}
            </h3>
            {children}
        </section>
    );
}

const RESULT_STYLE: Record<
    NonNullable<Person["verdicts"][number]["result"]> | "none",
    { icon: "check" | "clock" | "x" | "search"; className: string }
> = {
    met: {
        icon: "check",
        className: "bg-[color-mix(in_srgb,var(--good)_14%,transparent)] text-good",
    },
    partial: {
        icon: "clock",
        className: "bg-[color-mix(in_srgb,var(--warn)_14%,transparent)] text-warn",
    },
    missed: { icon: "x", className: "bg-[color-mix(in_srgb,var(--bad)_14%,transparent)] text-bad" },
    none: { icon: "search", className: "bg-soft2 text-faint" },
};

function Details({ person, compact = false }: { person: Person; compact?: boolean }) {
    const why = person.reason || person.profile.summary;
    const { career, skills } = person.profile;
    const shares = rubricShares(person.verdicts);
    return (
        <>
            {why && !compact ? (
                <Section title="Why Parley scored them this way">
                    <p className="m-0 font-prose text-[16.5px] leading-[1.6]">{why}</p>
                </Section>
            ) : null}
            {compact && why ? (
                <p className="mt-3 mb-0 font-prose text-[15.5px] leading-[1.55]">{why}</p>
            ) : null}
            <Section title="Evidence by rubric line" aside={`Fit line ${String(person.line)}`}>
                {person.verdicts.length === 0 ? (
                    <p className="m-0 text-[13px] text-faint">
                        Not scored yet. Parley scores each person against the rubric when they're
                        added.
                    </p>
                ) : (
                    <ul className="m-0 list-none p-0">
                        {person.verdicts.map((v, i) => {
                            const style = RESULT_STYLE[v.result ?? "none"];
                            return (
                                <li
                                    key={`${v.line}-${String(i)}`}
                                    className={cx(
                                        "grid items-center gap-2.5 border-t border-line py-2 text-[13.5px] first:border-t-0",
                                        compact
                                            ? "grid-cols-[22px_minmax(0,1fr)_auto]"
                                            : "grid-cols-[22px_150px_minmax(0,1fr)_auto] max-sm:grid-cols-[22px_minmax(0,1fr)_auto]",
                                    )}
                                >
                                    <span
                                        className={cx(
                                            "grid size-5 place-items-center rounded-full",
                                            style.className,
                                        )}
                                    >
                                        <Icon name={style.icon} size={12} stroke={2.4} />
                                    </span>
                                    <b className="font-medium">{v.line}</b>
                                    {compact ? null : (
                                        <span className="text-mute max-sm:col-start-2 max-sm:row-start-2">
                                            {v.evidence ||
                                                (v.result
                                                    ? "No evidence in the profile."
                                                    : "Not scored yet.")}
                                        </span>
                                    )}
                                    <span className="text-xs whitespace-nowrap text-faint">
                                        {resultLabel(v.result)}
                                        <span className="ml-1.5 font-mono">{shares[i]}%</span>
                                    </span>
                                </li>
                            );
                        })}
                    </ul>
                )}
            </Section>
            {!compact && career.length > 0 ? (
                <Section title="Career">
                    <ol className="m-0 list-none p-0">
                        {career.map((c, i) => (
                            <li
                                key={i}
                                className="relative grid grid-cols-[104px_14px_minmax(0,1fr)] gap-2.5 pb-3.5"
                            >
                                <time className="pt-0.5 font-mono text-xs text-faint">
                                    {careerRange(c)}
                                </time>
                                <i
                                    aria-hidden="true"
                                    className={cx(
                                        "relative z-[1] mt-[5px] size-[9px] rounded-full border-2",
                                        i === 0 ? "border-acc bg-acc" : "border-line2 bg-card",
                                    )}
                                />
                                {i < career.length - 1 ? (
                                    <span
                                        aria-hidden="true"
                                        className="absolute top-3.5 -bottom-0.5 left-[122px] w-px bg-line"
                                    />
                                ) : null}
                                <div>
                                    <b className="font-medium">
                                        {[c.title, c.company].filter(Boolean).join(", ")}
                                    </b>
                                    {c.detail ? (
                                        <small className="mt-0.5 block text-[12.5px] text-mute">
                                            {c.detail}
                                        </small>
                                    ) : null}
                                </div>
                            </li>
                        ))}
                    </ol>
                </Section>
            ) : null}
            {!compact && skills.length > 0 ? (
                <Section title="Skills">
                    <ul className="m-0 flex list-none flex-wrap gap-1.5 p-0">
                        {skills.map((s) => (
                            <li
                                key={s}
                                className="rounded-lg border border-line bg-card px-[9px] py-1 text-[12.5px]"
                            >
                                {s}
                            </li>
                        ))}
                    </ul>
                </Section>
            ) : null}
            <Section title="How to reach them">
                <div
                    className={cx(
                        "grid gap-2",
                        compact ? "grid-cols-2" : "grid-cols-3 max-sm:grid-cols-1",
                    )}
                >
                    <ReachTile icon="mail" title="Email">
                        {person.reach.emails.length
                            ? person.reach.emails.map((e) => (
                                  <span key={e.email} className="mb-1.5 block last:mb-0">
                                      <span className="block truncate text-ink">{e.email}</span>
                                      <span className="block">{EMAIL_LABELS[e.status]}</span>
                                      {person.reach.emails.length > 1 ? (
                                          <span className="block">
                                              {addressKind(e, e.email === person.reach.email)}
                                          </span>
                                      ) : null}
                                  </span>
                              ))
                            : "Not found yet. Parley looks for an address after you approve."}
                    </ReachTile>
                    <ReachTile icon="linkedin" title="LinkedIn">
                        {person.reach.linkedin?.startsWith("http") ? (
                            <a
                                href={person.reach.linkedin}
                                target="_blank"
                                rel="noreferrer noopener"
                                className="text-acc underline underline-offset-[3px]"
                            >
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

function ReachTile({
    icon,
    title,
    children,
}: {
    icon: "mail" | "linkedin" | "file";
    title: string;
    children: ReactNode;
}) {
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
