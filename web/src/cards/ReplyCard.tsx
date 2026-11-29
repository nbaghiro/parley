/* The reply card (plan 5, M5; d2's reply card and reply draft): a candidate's reply, what Parley
   read in it, and the answer it drafted. Sending approves the answer, and the worker sends it
   on the same thread once the send checks pass. A reply that came on LinkedIn is answered on
   LinkedIn, which Parley can't send on: the recruiter copies the answer, sends it there, and
   marks it sent. Taking over stops Parley from answering or
   following up with this person; "Not now" closes the reply without an answer.

   Keyboard, while the card has focus: A sends the answer (marks it sent, on LinkedIn), E edits it. While editing,
   Ctrl+Enter (Cmd+Enter on a Mac) saves and Escape cancels. */

import { useContext, useId, useRef, useState, type KeyboardEvent } from "react";

import { conversationPath } from "@/lib/candidate";
import { describeError } from "@/lib/api/http";
import { isPlainKey, isTypingTarget } from "@/lib/keys";
import { useLocation } from "@/lib/router";
import { Avatar } from "@/ui/Avatar";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";
import { Pill } from "@/ui/Pill";
import { cx } from "@/ui/cx";

import {
  INTENT_LABELS,
  answerEditArgs,
  answerEditErrors,
  intentTone,
  replyCan,
  replyNeedsYou,
  replyStatusLine,
  replyTitle,
  replyVia,
  toReplyData,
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

export function ReplyCard({ card, act }: CardProps) {
  const reply = toReplyData(card.data, card.ref);
  const can = replyCan(reply);
  const need = replyNeedsYou(reply);
  const status = replyStatusLine(reply);
  const { pathname } = useLocation();
  const placement = useContext(CardPlacementContext);
  // The candidate sheet has its own link to the conversation, and the conversation is this page.
  const own = reply.candidate.id ? conversationPath(reply.candidate.id) : null;
  // On the person's conversation page the reply is already there as a letter above the card.
  const onConversation = own !== null && pathname === own;
  const conversation = own && placement.place !== "sheet" && !onConversation ? own : null;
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

  async function run(verb: Verb, args: Record<string, unknown> = {}, done?: string): Promise<boolean> {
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
    setSubject(reply.answer?.subject ?? "");
    setBody(reply.answer?.body ?? "");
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
    const args = answerEditArgs(reply.channel, { subject: reply.answer?.subject ?? "", body: reply.answer?.body ?? "" }, edit);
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
        void save();
      }
      return;
    }
    if (isTypingTarget(event.target)) return;
    if (isPlainKey(event.nativeEvent, "a") && can.send) {
      event.preventDefault();
      event.stopPropagation();
      void run("send_answer");
    } else if (isPlainKey(event.nativeEvent, "e") && can.edit) {
      event.preventDefault();
      event.stopPropagation();
      startEditing();
    }
  }

  const shortcuts = [can.send ? "A" : null, can.edit ? "E" : null].filter(Boolean).join(" ");
  const first = reply.candidate.name.split(/\s+/)[0] || reply.candidate.name;
  const linkedin = reply.channel === "linkedin";

  async function copyAnswer() {
    try {
      await navigator.clipboard.writeText(reply.answer?.body ?? "");
      setNote({ tone: "good", text: `Copied. Send it to ${first} on LinkedIn, then mark it sent.` });
    } catch {
      setNote({ tone: "bad", text: "Parley couldn't copy the answer. Select the text and copy it yourself." });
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
      <header className={cx("flex items-center gap-2 px-4 py-[11px] text-[13.5px] text-mute", need && "bg-hl")}>
        <span className="text-faint">
          <Icon name="message" size={15} />
        </span>
        <b className="min-w-0 truncate font-semibold text-ink">{replyTitle(reply)}</b>
        <span className="truncate max-sm:hidden">{replyVia(reply)}</span>
        {reply.otherSender ? (
          <span data-testid="reply-sender" className="truncate text-faint max-sm:hidden">
            from {reply.otherSender}
          </span>
        ) : null}
        <span className="ml-auto flex flex-none items-center gap-1.5">
          {reply.intent ? <Pill tone={intentTone(reply.intent)}>{INTENT_LABELS[reply.intent]}</Pill> : null}
        </span>
      </header>

      {onConversation ? (
        reply.summary ? <p className="m-0 px-4 pt-1 pb-3.5 text-[13.5px] text-mute">{reply.summary}</p> : null
      ) : (
        <div className="grid grid-cols-[30px_minmax(0,1fr)] gap-3 px-4 pt-1 pb-3.5">
          <Avatar name={reply.candidate.name} seed={reply.candidate.id || reply.candidate.name} />
          <div className="min-w-0">
            {reply.subject ? <div className="mb-1 text-[12.5px] text-faint">{reply.subject}</div> : null}
            <blockquote data-testid="reply-body" className="m-0 font-prose text-[15.5px] leading-[1.6] whitespace-pre-wrap">
              {reply.body || "The reply had no text."}
            </blockquote>
            {reply.summary ? <p className="m-0 mt-2.5 text-[13.5px] text-mute">{reply.summary}</p> : null}
          </div>
        </div>
      )}

      {reply.answer || editing ? (
        <div className="border-t border-line px-4 pt-3 pb-4" aria-label="Parley's answer" role="group">
          <div className="mb-1.5 flex items-center gap-2 text-[12.5px] text-faint">
            <Icon name={reply.channel === "linkedin" ? "linkedin" : "mail"} size={13} />
            <span>
              {reply.answer?.status === "sent" ? "Your answer" : "Parley's answer"}
              {reply.channel === "email" ? ", on the same email thread" : ", to send on LinkedIn"}
            </span>
          </div>
          {editing ? (
            <form
              aria-label="Edit answer"
              data-own-escape=""
              className="flex flex-col gap-2.5"
              onSubmit={(e) => {
                e.preventDefault();
                void save();
              }}
            >
              {reply.channel === "email" ? (
                <div>
                  <label htmlFor={ids.subject} className="mb-1 block text-[12.5px] font-medium text-faint">
                    Subject
                  </label>
                  <input
                    id={ids.subject}
                    value={subject}
                    aria-invalid={errors.subject ? true : undefined}
                    onChange={(e) => setSubject(e.target.value)}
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
                <label htmlFor={ids.body} className="mb-1 block text-[12.5px] font-medium text-faint">
                  Answer
                </label>
                <textarea
                  id={ids.body}
                  ref={bodyBox}
                  value={body}
                  rows={Math.min(14, Math.max(4, body.split("\n").length + 1))}
                  aria-invalid={errors.body ? true : undefined}
                  onChange={(e) => setBody(e.target.value)}
                  className={cx(field, "resize-y font-prose text-[15.5px] leading-[1.6]")}
                />
                {errors.body ? (
                  <p role="alert" className="m-0 mt-1 text-[12.5px] text-bad">
                    {errors.body}
                  </p>
                ) : null}
              </div>
            </form>
          ) : reply.answer ? (
            <>
              {reply.answer.subject && reply.channel === "email" ? <div className="mb-1.5 text-[14px] font-semibold">{reply.answer.subject}</div> : null}
              <div data-testid="reply-answer" className="font-prose text-[15.5px] leading-[1.6] whitespace-pre-wrap">
                {reply.answer.body}
              </div>
            </>
          ) : null}
        </div>
      ) : null}

      {note ? (
        <p
          role={note.tone === "bad" ? "alert" : "status"}
          className={cx("m-0 border-t border-line px-4 py-2 text-[13px]", note.tone === "bad" ? "text-bad" : "text-good")}
        >
          {note.text}
        </p>
      ) : null}

      {confirmTakeOver ? (
        <footer className="flex flex-wrap items-center gap-2 border-t border-line py-2.5 pr-3 pl-4">
          <span className="mr-auto text-[13px] text-ink">
            Take over from Parley? It stops follow-ups and won't answer {first} for you. You reply from your own inbox.
          </span>
          <Button variant="ghost" size="sm" disabled={busy !== null} onClick={() => setConfirmTakeOver(false)}>
            Keep Parley on it
          </Button>
          <Button
            size="sm"
            busy={busy === "take_over"}
            onClick={async () => {
              if (await run("take_over", {}, `${first} is handed to you.`)) setConfirmTakeOver(false);
            }}
          >
            Take over
          </Button>
        </footer>
      ) : editing ? (
        <footer className="flex flex-wrap items-center gap-2 border-t border-line py-2.5 pr-3 pl-4">
          <span className="mr-auto text-[12.5px] text-faint">Ctrl+Enter saves, Esc cancels</span>
          <Button variant="ghost" size="sm" disabled={busy !== null} onClick={stopEditing}>
            Cancel
          </Button>
          <Button variant="primary" size="sm" busy={busy === "edit_answer"} onClick={() => void save()}>
            {busy === "edit_answer" ? "Saving" : "Save"}
          </Button>
        </footer>
      ) : (
        <footer className="flex flex-wrap items-center gap-x-2 gap-y-1.5 border-t border-line py-2.5 pr-3 pl-4">
          <span
            data-testid="reply-status"
            className={cx(
              "min-w-0 flex-1 basis-[220px] text-[12.5px]",
              status.tone === "good" ? "text-good" : status.tone === "bad" ? "text-bad" : status.tone === "need" ? "text-hl-ink" : "text-faint",
            )}
          >
            {status.text}
          </span>
          <span className="ml-auto flex flex-none flex-wrap items-center justify-end gap-2">
            {conversation ? (
              <Link
                to={conversation}
                className="inline-flex h-7 items-center rounded-lg px-2.5 text-[12.5px] font-medium text-acc no-underline hover:bg-soft"
              >
                Open conversation
              </Link>
            ) : null}
            {can.notNow ? (
              <Button
                variant="ghost"
                size="sm"
                busy={busy === "not_now"}
                disabled={busy !== null}
                onClick={() => void run("not_now", {}, `Marked not now. Parley won't follow up with ${first}.`)}
              >
                Not now
              </Button>
            ) : null}
            {can.takeOver ? (
              <Button variant="ghost" size="sm" disabled={busy !== null} onClick={() => setConfirmTakeOver(true)}>
                <Icon name="handoff" size={14} />
                Take over
              </Button>
            ) : null}
            {can.edit ? (
              <Button size="sm" disabled={busy !== null} onClick={startEditing} aria-keyshortcuts="E" title={reply.answer ? "Edit (E)" : "Write an answer (E)"}>
                <Icon name="edit" size={13} />
                {reply.answer ? "Edit" : "Write answer"}
              </Button>
            ) : null}
            {reply.state === "open" && reply.answer && linkedin ? (
              <>
                <Button size="sm" disabled={busy !== null} onClick={() => void copyAnswer()}>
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
                  onClick={() => void run("send_answer", {}, "Marked sent.")}
                >
                  <Icon name="check" size={14} />
                  {busy === "send_answer" ? "Saving" : "Mark sent"}
                </Button>
              </>
            ) : reply.state === "open" && reply.answer ? (
              <Button
                variant="primary"
                size="sm"
                busy={busy === "send_answer"}
                disabled={busy !== null || !can.send}
                aria-keyshortcuts="A"
                title="Send answer (A)"
                onClick={() => void run("send_answer")}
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
