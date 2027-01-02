/* The reply card (product.md, Cards; d2's reply card and reply draft): a candidate's reply, what
   Parley read in it, and the answer it drafted. Sending approves the answer, and the worker sends
   it on the same thread once the send checks pass. A reply that came on LinkedIn is answered on
   LinkedIn, which Parley can't send on: the recruiter copies the answer, sends it there, and marks
   it sent. Taking over stops Parley from answering or following up with this person; "Not now"
   closes the reply without an answer.

   Keyboard, while the card has focus: A sends the answer (marks it sent, on LinkedIn), E edits
   it, O opens the person's timeline. While editing, Ctrl+Enter (Cmd+Enter on a Mac) saves and Escape cancels. */

import { useContext, useId, useRef, useState, type KeyboardEvent } from "react";

import type { CardOf } from "@/lib/api/conversation";
import { describeError } from "@/lib/api/http";
import { openCandidate } from "@/lib/candidate";
import { firstName } from "@/lib/format";
import { isPlainKey, isTypingTarget } from "@/lib/keys";
import { Avatar } from "@/ui/Avatar";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { Icon } from "@/ui/Icon";
import { Pill } from "@/ui/Pill";
import { cx } from "@/ui/cx";

import {
    INTENT_LABELS,
    answerOf,
    answerEditArgs,
    answerEditErrors,
    intentTone,
    replyCan,
    replyNeedsYou,
    replyStatusLine,
    replyTitle,
    replyVia,
    type AnswerEditErrors,
} from "./reply";
import { useEditFocus } from "./editFocus";
import { CardPlacementContext, type CardProps } from "./types";

type Verb = "send_answer" | "edit_answer" | "take_over" | "not_now";

const FAILED: Record<Verb, string> = {
    send_answer: "The answer couldn't be sent. Try again.",
    edit_answer: "Your changes couldn't be saved. Try again.",
    take_over: "Parley couldn't hand this conversation to you. Try again.",
    not_now: "This reply couldn't be marked not now. Try again.",
};

const field =
    "w-full rounded-lg border-0 bg-soft px-3 py-2.5 text-ink shadow-[inset_0_0_0_1px_var(--line2)] outline-none focus:shadow-[inset_0_0_0_1.5px_var(--acc)] aria-[invalid=true]:shadow-[inset_0_0_0_1.5px_var(--bad)]";

export function ReplyCard({ card: reply, act }: CardProps<CardOf<"reply">>) {
    const answer = answerOf(reply);
    const can = replyCan(reply);
    const need = replyNeedsYou(reply);
    const status = replyStatusLine(reply);
    const placement = useContext(CardPlacementContext);
    // In the person sheet the whole timeline is already there.
    const openable = placement.place !== "sheet" ? reply.candidate.id : null;
    const ids = { subject: useId(), body: useId() };

    const [busy, setBusy] = useState<Verb | null>(null);
    const [editing, setEditing] = useState(false);
    const [confirmTakeOver, setConfirmTakeOver] = useState(false);
    const [subject, setSubject] = useState("");
    const [body, setBody] = useState("");
    const [errors, setErrors] = useState<AnswerEditErrors>({});
    const [note, setNote] = useState<{ tone: "good" | "bad"; text: string } | null>(null);
    const frame = useRef<HTMLElement>(null);
    const bodyBox = useRef<HTMLTextAreaElement>(null);
    const { focusBox, focusFrame } = useEditFocus(editing, frame, bodyBox);

    async function run(
        verb: Verb,
        args: Record<string, unknown> = {},
        done?: string,
    ): Promise<boolean> {
        setBusy(verb);
        setNote(null);
        try {
            await act(verb, args);
            if (done) setNote({ tone: "good", text: done });
            return true;
        } catch (e) {
            setNote({ tone: "bad", text: describeError(e, FAILED[verb]) });
            return false;
        } finally {
            setBusy(null);
        }
    }

    function startEditing() {
        setSubject(answer?.subject ?? "");
        setBody(answer?.body ?? "");
        setErrors({});
        setNote(null);
        setConfirmTakeOver(false);
        setEditing(true);
        focusBox();
    }

    function stopEditing() {
        setEditing(false);
        setErrors({});
        focusFrame();
    }

    async function save() {
        const edit = { subject, body };
        const found = answerEditErrors(edit);
        setErrors(found);
        if (Object.keys(found).length) return;
        const args = answerEditArgs(
            reply.channel,
            { subject: answer?.subject ?? "", body: answer?.body ?? "" },
            edit,
        );
        if (!args) {
            stopEditing();
            return;
        }
        if (await run("edit_answer", args, "Your changes are saved.")) stopEditing();
    }

    function onKeyDown(event: KeyboardEvent<HTMLElement>) {
        if (busy) return;
        if (editing) {
            if (event.key === "Escape") {
                event.preventDefault();
                event.stopPropagation();
                stopEditing();
            } else if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
                event.preventDefault();
                save().catch(() => undefined);
            }
            return;
        }
        if (isTypingTarget(event.target)) return;
        if (isPlainKey(event.nativeEvent, "a") && can.send) {
            event.preventDefault();
            event.stopPropagation();
            run("send_answer").catch(() => undefined);
        } else if (isPlainKey(event.nativeEvent, "e") && can.edit) {
            event.preventDefault();
            event.stopPropagation();
            startEditing();
        } else if (isPlainKey(event.nativeEvent, "o") && openable) {
            event.preventDefault();
            event.stopPropagation();
            openCandidate(openable);
        }
    }

    const shortcuts = [can.send ? "A" : null, can.edit ? "E" : null, openable ? "O" : null]
        .filter(Boolean)
        .join(" ");
    const first = firstName(reply.candidate.name) || reply.candidate.name;
    const linkedin = reply.channel === "linkedin";

    async function copyAnswer() {
        try {
            await navigator.clipboard.writeText(answer?.body ?? "");
            setNote({
                tone: "good",
                text: `Copied. Send it to ${first} on LinkedIn, then mark it sent.`,
            });
        } catch {
            setNote({
                tone: "bad",
                text: "Parley couldn't copy the answer. Select the text and copy it yourself.",
            });
        }
    }

    return (
        <Card
            need={need}
            label={replyTitle(reply)}
            data-card="reply"
            data-state={reply.state}
            className="outline-none focus-visible:ring-2 focus-visible:ring-acc"
            ref={frame}
            tabIndex={0}
            aria-keyshortcuts={shortcuts || undefined}
            onKeyDown={onKeyDown}
        >
            <header
                className={cx(
                    "flex items-center gap-2 px-4 py-[11px] text-[13.5px] text-mute",
                    need && "bg-hl",
                )}
            >
                <span className="text-faint">
                    <Icon name="message" size={15} />
                </span>
                <b className="min-w-0 truncate font-semibold text-ink">{replyTitle(reply)}</b>
                <span className="truncate max-sm:hidden">{replyVia(reply)}</span>
                <span className="ml-auto flex flex-none items-center gap-1.5">
                    {reply.intent ? (
                        <Pill tone={intentTone(reply.intent)}>{INTENT_LABELS[reply.intent]}</Pill>
                    ) : null}
                </span>
            </header>

            <div className="grid grid-cols-[30px_minmax(0,1fr)] gap-3 px-4 pt-1 pb-3.5">
                <Avatar name={reply.candidate.name} seed={reply.candidate.id} />
                <div className="min-w-0">
                    {reply.subject ? (
                        <div className="mb-1 text-[12.5px] text-faint">{reply.subject}</div>
                    ) : null}
                    <blockquote
                        data-testid="reply-body"
                        className="m-0 font-prose text-[15.5px] leading-[1.6] whitespace-pre-wrap"
                    >
                        {reply.body || "The reply had no text."}
                    </blockquote>
                    {reply.summary ? (
                        <p className="m-0 mt-2.5 text-[13.5px] text-mute">{reply.summary}</p>
                    ) : null}
                </div>
            </div>

            {answer || editing ? (
                <div
                    className="border-t border-line px-4 pt-3 pb-4"
                    aria-label="Parley's answer"
                    role="group"
                >
                    <div className="mb-1.5 flex items-center gap-2 text-[12.5px] text-faint">
                        <Icon name={reply.channel === "linkedin" ? "linkedin" : "mail"} size={13} />
                        <span>
                            {answer?.status === "sent" ? "Your answer" : "Parley's answer"}
                            {reply.channel === "email"
                                ? ", on the same email thread"
                                : ", to send on LinkedIn"}
                        </span>
                    </div>
                    {editing ? (
                        <form
                            aria-label="Edit answer"
                            data-own-escape=""
                            className="flex flex-col gap-2.5"
                            onSubmit={(e) => {
                                e.preventDefault();
                                save().catch(() => undefined);
                            }}
                        >
                            {reply.channel === "email" ? (
                                <div>
                                    <label
                                        htmlFor={ids.subject}
                                        className="mb-1 block text-[12.5px] font-medium text-faint"
                                    >
                                        Subject
                                    </label>
                                    <input
                                        id={ids.subject}
                                        value={subject}
                                        aria-invalid={errors.subject ? true : undefined}
                                        onChange={(e) => {
                                            setSubject(e.target.value);
                                        }}
                                        className={cx(field, "text-[14px] font-semibold")}
                                    />
                                    {errors.subject ? (
                                        <p role="alert" className="m-0 mt-1 text-[12.5px] text-bad">
                                            {errors.subject}
                                        </p>
                                    ) : null}
                                </div>
                            ) : null}
                            <div>
                                <label
                                    htmlFor={ids.body}
                                    className="mb-1 block text-[12.5px] font-medium text-faint"
                                >
                                    Answer
                                </label>
                                <textarea
                                    id={ids.body}
                                    ref={bodyBox}
                                    value={body}
                                    rows={Math.min(14, Math.max(4, body.split("\n").length + 1))}
                                    aria-invalid={errors.body ? true : undefined}
                                    onChange={(e) => {
                                        setBody(e.target.value);
                                    }}
                                    className={cx(
                                        field,
                                        "resize-y font-prose text-[15.5px] leading-[1.6]",
                                    )}
                                />
                                {errors.body ? (
                                    <p role="alert" className="m-0 mt-1 text-[12.5px] text-bad">
                                        {errors.body}
                                    </p>
                                ) : null}
                            </div>
                        </form>
                    ) : answer ? (
                        <>
                            {answer.subject && reply.channel === "email" ? (
                                <div className="mb-1.5 text-[14px] font-semibold">
                                    {answer.subject}
                                </div>
                            ) : null}
                            <div
                                data-testid="reply-answer"
                                className="font-prose text-[15.5px] leading-[1.6] whitespace-pre-wrap"
                            >
                                {answer.body}
                            </div>
                        </>
                    ) : null}
                </div>
            ) : null}

            {note ? (
                <p
                    role={note.tone === "bad" ? "alert" : "status"}
                    className={cx(
                        "m-0 border-t border-line px-4 py-2 text-[13px]",
                        note.tone === "bad" ? "text-bad" : "text-good",
                    )}
                >
                    {note.text}
                </p>
            ) : null}

            {confirmTakeOver && can.takeOver ? (
                <footer className="flex flex-wrap items-center gap-2 border-t border-line py-2.5 pr-3 pl-4">
                    <span className="mr-auto text-[13px] text-ink">
                        Take over from Parley? It stops follow-ups and won't answer {first} for you.
                        You reply from your own inbox.
                    </span>
                    <Button
                        variant="ghost"
                        size="sm"
                        disabled={busy !== null}
                        onClick={() => {
                            setConfirmTakeOver(false);
                        }}
                    >
                        Keep Parley on it
                    </Button>
                    <Button
                        size="sm"
                        busy={busy === "take_over"}
                        onClick={() => {
                            run("take_over", {}, `${first} is handed to you.`)
                                .then((ok) => {
                                    if (ok) setConfirmTakeOver(false);
                                })
                                .catch(() => undefined);
                        }}
                    >
                        Take over
                    </Button>
                </footer>
            ) : editing ? (
                <footer className="flex flex-wrap items-center gap-2 border-t border-line py-2.5 pr-3 pl-4">
                    <span className="mr-auto text-[12.5px] text-faint">
                        Ctrl+Enter saves, Esc cancels
                    </span>
                    <Button
                        variant="ghost"
                        size="sm"
                        disabled={busy !== null}
                        onClick={stopEditing}
                    >
                        Cancel
                    </Button>
                    <Button
                        variant="primary"
                        size="sm"
                        busy={busy === "edit_answer"}
                        onClick={() => {
                            save().catch(() => undefined);
                        }}
                    >
                        {busy === "edit_answer" ? "Saving" : "Save"}
                    </Button>
                </footer>
            ) : (
                <footer className="flex flex-wrap items-center gap-x-2 gap-y-1.5 border-t border-line py-2.5 pr-3 pl-4">
                    <span
                        data-testid="reply-status"
                        className={cx(
                            "min-w-0 flex-1 basis-[220px] text-[12.5px]",
                            status.tone === "good"
                                ? "text-good"
                                : status.tone === "bad"
                                  ? "text-bad"
                                  : status.tone === "need"
                                    ? "text-hl-ink"
                                    : "text-faint",
                        )}
                    >
                        {status.text}
                    </span>
                    <span className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-2">
                        {openable ? (
                            <button
                                type="button"
                                onClick={() => {
                                    openCandidate(openable);
                                }}
                                className="inline-flex h-7 cursor-pointer items-center rounded-lg border-0 bg-transparent px-2.5 text-[12.5px] font-medium text-acc hover:bg-soft"
                            >
                                Open timeline
                            </button>
                        ) : null}
                        {can.notNow ? (
                            <Button
                                variant="ghost"
                                size="sm"
                                busy={busy === "not_now"}
                                disabled={busy !== null}
                                onClick={() => {
                                    run("not_now").catch(() => undefined);
                                }}
                            >
                                Not now
                            </Button>
                        ) : null}
                        {can.takeOver ? (
                            <Button
                                variant="ghost"
                                size="sm"
                                disabled={busy !== null}
                                onClick={() => {
                                    setConfirmTakeOver(true);
                                }}
                            >
                                <Icon name="handoff" size={14} />
                                Take over
                            </Button>
                        ) : null}
                        {can.edit ? (
                            <Button
                                size="sm"
                                disabled={busy !== null}
                                onClick={startEditing}
                                aria-keyshortcuts="E"
                                title={answer ? "Edit (E)" : "Write an answer (E)"}
                            >
                                <Icon name="edit" size={13} />
                                {answer ? "Edit" : "Write answer"}
                            </Button>
                        ) : null}
                        {reply.state === "open" && answer && linkedin ? (
                            <>
                                <Button
                                    size="sm"
                                    disabled={busy !== null}
                                    onClick={() => {
                                        copyAnswer().catch(() => undefined);
                                    }}
                                >
                                    <Icon name="linkedin" size={13} />
                                    Copy
                                </Button>
                                <Button
                                    variant="primary"
                                    size="sm"
                                    busy={busy === "send_answer"}
                                    disabled={busy !== null || !can.send}
                                    aria-keyshortcuts="A"
                                    title="Mark sent (A)"
                                    onClick={() => {
                                        run("send_answer", {}, "Marked sent.").catch(
                                            () => undefined,
                                        );
                                    }}
                                >
                                    <Icon name="check" size={14} />
                                    {busy === "send_answer" ? "Saving" : "Mark sent"}
                                </Button>
                            </>
                        ) : reply.state === "open" && answer ? (
                            <Button
                                variant="primary"
                                size="sm"
                                busy={busy === "send_answer"}
                                disabled={busy !== null || !can.send}
                                aria-keyshortcuts="A"
                                title="Send answer (A)"
                                onClick={() => {
                                    run("send_answer").catch(() => undefined);
                                }}
                            >
                                <Icon name="send" size={14} />
                                {busy === "send_answer" ? "Sending" : "Send answer"}
                            </Button>
                        ) : null}
                    </span>
                </footer>
            )}
        </Card>
    );
}
