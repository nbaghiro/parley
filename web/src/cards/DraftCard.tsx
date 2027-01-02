/* The draft card (product.md, Cards; d2's draftCard): a message Parley wrote, waiting for the
   recruiter. An email is approved here and the worker sends it from Gmail once the send checks
   pass. A LinkedIn note is never sent by Parley: Copy and open puts the note on the clipboard and
   opens the person's profile, the recruiter sends it there, then marks it sent. An InMail works
   the same way, with its subject and message copied one at a time.

   Keyboard, while the card has focus: A approves an email, E edits, O opens the person. While
   editing, Ctrl+Enter
   (Cmd+Enter on a Mac) saves and Escape cancels. */

import { useContext, useId, useRef, useState, type KeyboardEvent } from "react";

import type { CardOf } from "@/lib/api/conversation";
import { describeError } from "@/lib/api/http";
import { openCandidate } from "@/lib/candidate";
import { isPlainKey, isTypingTarget } from "@/lib/keys";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";
import { Pill } from "@/ui/Pill";
import { cx } from "@/ui/cx";

import {
    INMAIL_BODY_MAX,
    LINKEDIN_NOTE_MAX,
    draftCan,
    draftEditErrors,
    draftKind,
    draftNeedsYou,
    draftStatusLine,
    draftTitle,
    draftVia,
    editArgs,
    emailNote,
    linkedinHref,
    noteCounter,
    type DraftEditErrors,
} from "./draft";
import { useEditFocus } from "./editFocus";
import { CardPlacementContext, type CardProps } from "./types";

type Verb = "approve" | "edit" | "discard" | "copy_open" | "mark_sent" | "cancel";

const FAILED: Record<Verb, string> = {
    approve: "This draft couldn't be approved. Try again.",
    edit: "Your changes couldn't be saved. Try again.",
    discard: "This draft couldn't be discarded. Try again.",
    copy_open: "Parley couldn't record that you opened LinkedIn. You can still send the note.",
    mark_sent: "This note couldn't be marked sent. Try again.",
    cancel: "The send couldn't be cancelled. It may already have gone. Try again.",
};

const field =
    "w-full rounded-lg border-0 bg-soft px-3 py-2.5 text-ink shadow-[inset_0_0_0_1px_var(--line2)] outline-none focus:shadow-[inset_0_0_0_1.5px_var(--acc)] aria-[invalid=true]:shadow-[inset_0_0_0_1.5px_var(--bad)]";

export function DraftCard({ card: draft, act }: CardProps<CardOf<"draft">>) {
    const can = draftCan(draft);
    const need = draftNeedsYou(draft);
    const status = draftStatusLine(draft);
    const linkedin = draft.channel === "linkedin";
    const kind = draftKind(draft);
    const inmail = kind === "inmail";
    // In the person sheet the person is already open.
    const openable = useContext(CardPlacementContext).place !== "sheet";
    const ids = { subject: useId(), body: useId() };

    const [busy, setBusy] = useState<Verb | null>(null);
    const [editing, setEditing] = useState(false);
    const [confirmDiscard, setConfirmDiscard] = useState(false);
    const [subject, setSubject] = useState("");
    const [body, setBody] = useState("");
    const [errors, setErrors] = useState<DraftEditErrors>({});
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
        setSubject(draft.subject);
        setBody(draft.body);
        setErrors({});
        setNote(null);
        setConfirmDiscard(false);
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
        const found = draftEditErrors(kind, edit);
        setErrors(found);
        if (Object.keys(found).length) return;
        const args = editArgs(kind, { subject: draft.subject, body: draft.body }, edit);
        if (!args) {
            stopEditing();
            return;
        }
        if (await run("edit", args, "Your changes are saved.")) stopEditing();
    }

    // Without a clipboard (an insecure page, an old browser) the text still shows to copy by hand.
    function copyText(text: string): Promise<boolean> {
        return Promise.resolve()
            .then(() => navigator.clipboard.writeText(text))
            .then(
                () => true,
                () => false,
            );
    }

    async function copyPart(part: "subject" | "message") {
        setNote(null);
        const copied = await copyText(part === "subject" ? draft.subject : draft.body);
        setNote(
            copied
                ? {
                      tone: "good",
                      text:
                          part === "subject"
                              ? "The subject is copied. Paste it into the InMail on LinkedIn."
                              : "The message is copied. Paste it into the InMail, send it, then mark it sent here.",
                  }
                : {
                      tone: "bad",
                      text: `The ${part} couldn't be copied. Select the text above and copy it.`,
                  },
        );
    }

    async function copyOpen() {
        const href = linkedinHref(draft.candidate.linkedin);
        if (!href) return;
        // Opened inside the click, before anything is awaited, so the browser allows the new tab.
        window.open(href, "_blank", "noopener,noreferrer");
        if (inmail) {
            if (await run("copy_open"))
                setNote({
                    tone: "good",
                    text: "Their profile is open. Start an InMail there, then copy the subject and message.",
                });
            return;
        }
        const copied = await copyText(draft.body);
        const ok = await run("copy_open");
        if (ok) {
            setNote(
                copied
                    ? {
                          tone: "good",
                          text: "The note is copied. Paste it into LinkedIn, send it, then mark it sent here.",
                      }
                    : {
                          tone: "bad",
                          text: "The note couldn't be copied. Select the text above and copy it, then mark it sent here.",
                      },
            );
        }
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
        if (isPlainKey(event.nativeEvent, "a") && can.approve) {
            event.preventDefault();
            event.stopPropagation();
            run("approve").catch(() => undefined);
        } else if (isPlainKey(event.nativeEvent, "e") && can.edit) {
            event.preventDefault();
            event.stopPropagation();
            startEditing();
        } else if (isPlainKey(event.nativeEvent, "o") && openable) {
            event.preventDefault();
            event.stopPropagation();
            openCandidate(draft.candidate.id);
        }
    }

    const counter = linkedin
        ? noteCounter(editing ? body : draft.body, inmail ? INMAIL_BODY_MAX : LINKEDIN_NOTE_MAX)
        : null;
    const shortcuts = [can.approve ? "A" : null, can.edit ? "E" : null, openable ? "O" : null]
        .filter(Boolean)
        .join(" ");

    return (
        <Card
            need={need}
            label={draftTitle(draft)}
            data-card="draft"
            data-status={draft.status}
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
                    <Icon name={linkedin ? "linkedin" : "mail"} size={15} />
                </span>
                <b className="min-w-0 truncate font-semibold text-ink">{draftTitle(draft)}</b>
                <span className="truncate max-sm:hidden">{draftVia(draft)}</span>
                {draft.candidate.fit !== null ? (
                    <span className="ml-auto flex-none">
                        <Pill>{draft.candidate.fit} fit</Pill>
                    </span>
                ) : null}
            </header>

            {editing ? (
                <form
                    aria-label="Edit draft"
                    data-own-escape=""
                    className="flex flex-col gap-2.5 px-4 pt-1 pb-4"
                    onSubmit={(e) => {
                        e.preventDefault();
                        save().catch(() => undefined);
                    }}
                >
                    {linkedin && !inmail ? null : (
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
                    )}
                    <div>
                        <label
                            htmlFor={ids.body}
                            className="mb-1 block text-[12.5px] font-medium text-faint"
                        >
                            {linkedin && !inmail ? "Note" : "Message"}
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
                            className={cx(field, "resize-y font-prose text-[15.5px] leading-[1.6]")}
                        />
                        {errors.body ? (
                            <p role="alert" className="m-0 mt-1 text-[12.5px] text-bad">
                                {errors.body}
                            </p>
                        ) : null}
                    </div>
                </form>
            ) : (
                <div className="px-4 pt-0.5 pb-4">
                    {!linkedin && draft.to ? (
                        <div className="mb-1.5 text-[12.5px] text-faint">
                            To {draft.to}
                            {emailNote(draft.candidate.email_status)
                                ? `, ${emailNote(draft.candidate.email_status)}`
                                : ""}
                        </div>
                    ) : null}
                    {draft.subject && (!linkedin || inmail) ? (
                        <div data-testid="draft-subject" className="mb-2 text-[14px] font-semibold">
                            {draft.subject}
                        </div>
                    ) : null}
                    <div
                        data-testid="draft-body"
                        className="font-prose text-[15.5px] leading-[1.6] whitespace-pre-wrap"
                    >
                        {draft.body}
                    </div>
                </div>
            )}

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

            {confirmDiscard ? (
                <footer className="flex flex-wrap items-center gap-2 border-t border-line py-2.5 pr-3 pl-4">
                    <span className="mr-auto text-[13px] text-ink">
                        {draft.discard_skips
                            ? `Discard this intro? Nothing will be sent, and ${draft.candidate.name} moves to Skipped.`
                            : `Discard this draft? Nothing will be sent to ${draft.candidate.name}.`}
                    </span>
                    <Button
                        variant="ghost"
                        size="sm"
                        disabled={busy !== null}
                        onClick={() => {
                            setConfirmDiscard(false);
                        }}
                    >
                        Keep it
                    </Button>
                    <Button
                        size="sm"
                        busy={busy === "discard"}
                        onClick={() => {
                            run("discard")
                                .then((ok) => {
                                    if (ok) setConfirmDiscard(false);
                                })
                                .catch(() => undefined);
                        }}
                    >
                        Discard
                    </Button>
                </footer>
            ) : editing ? (
                <footer className="flex flex-wrap items-center gap-2 border-t border-line py-2.5 pr-3 pl-4">
                    <span className="mr-auto text-[12.5px] text-faint">
                        {counter ? (
                            <span className={cx("font-mono", counter.over && "text-bad")}>
                                {counter.text}
                            </span>
                        ) : null}
                        {counter ? " · " : null}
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
                        busy={busy === "edit"}
                        onClick={() => {
                            save().catch(() => undefined);
                        }}
                    >
                        {busy === "edit" ? "Saving" : "Save"}
                    </Button>
                </footer>
            ) : (
                <footer className="flex flex-wrap items-center gap-2 border-t border-line py-2.5 pr-3 pl-4">
                    <span
                        data-testid="draft-status"
                        className={cx(
                            "mr-auto text-[12.5px]",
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
                        {status.tone === "bad" &&
                        draft.channel === "email" &&
                        !draft.from &&
                        draft.status !== "sent" ? (
                            <>
                                {" "}
                                <Link
                                    to="/settings"
                                    className="font-medium text-acc underline underline-offset-[3px]"
                                >
                                    Open Settings
                                </Link>
                            </>
                        ) : null}
                    </span>
                    {can.cancel ? (
                        <Button
                            variant="ghost"
                            size="sm"
                            busy={busy === "cancel"}
                            disabled={busy !== null}
                            onClick={() => {
                                run(
                                    "cancel",
                                    {},
                                    "Cancelled. It's back to a draft for you to approve, edit or discard.",
                                ).catch(() => undefined);
                            }}
                        >
                            Cancel send
                        </Button>
                    ) : null}
                    {can.discard ? (
                        <Button
                            variant="ghost"
                            size="sm"
                            disabled={busy !== null}
                            onClick={() => {
                                setConfirmDiscard(true);
                            }}
                        >
                            Discard
                        </Button>
                    ) : null}
                    {can.edit ? (
                        <Button
                            size="sm"
                            disabled={busy !== null}
                            onClick={startEditing}
                            aria-keyshortcuts="E"
                            title="Edit (E)"
                        >
                            <Icon name="edit" size={13} />
                            Edit
                        </Button>
                    ) : null}
                    {can.copyOpen ? (
                        <Button
                            size="sm"
                            busy={busy === "copy_open"}
                            disabled={busy !== null}
                            onClick={() => {
                                copyOpen().catch(() => undefined);
                            }}
                        >
                            <Icon name="linkedin" size={13} />
                            {inmail ? "Open LinkedIn" : "Copy and open LinkedIn"}
                        </Button>
                    ) : null}
                    {can.copyOpen && inmail ? (
                        <>
                            <Button
                                size="sm"
                                disabled={busy !== null}
                                onClick={() => {
                                    copyPart("subject").catch(() => undefined);
                                }}
                            >
                                Copy subject
                            </Button>
                            <Button
                                size="sm"
                                disabled={busy !== null}
                                onClick={() => {
                                    copyPart("message").catch(() => undefined);
                                }}
                            >
                                Copy message
                            </Button>
                        </>
                    ) : null}
                    {can.markSent ? (
                        <Button
                            size="sm"
                            busy={busy === "mark_sent"}
                            disabled={busy !== null}
                            onClick={() => {
                                run(
                                    "mark_sent",
                                    {},
                                    `Marked sent. ${draft.candidate.name} is now contacted.`,
                                ).catch(() => undefined);
                            }}
                        >
                            <Icon name="check" size={14} stroke={2.2} />
                            {busy === "mark_sent" ? "Saving" : "I sent it"}
                        </Button>
                    ) : null}
                    {draft.channel === "email" &&
                    (draft.status === "draft" || draft.status === "failed") ? (
                        <Button
                            variant="primary"
                            size="sm"
                            busy={busy === "approve"}
                            disabled={busy !== null || !can.approve}
                            aria-keyshortcuts="A"
                            title="Approve and send (A)"
                            onClick={() => {
                                run("approve").catch(() => undefined);
                            }}
                        >
                            <Icon name="check" size={14} stroke={2.2} />
                            {busy === "approve" ? "Approving" : "Approve and send"}
                        </Button>
                    ) : null}
                </footer>
            )}
        </Card>
    );
}
