/* The candidate conversation (M5, d2's conversation screen): a person's email and LinkedIn
   history as letters, oldest first, with a line where the conversation moves from one channel
   to the other, and the reply that's still open under them. Read from
   `GET /api/messages?candidate={id}`. */

import type { Message } from "@/lib/api/conversation";
import { history, waitingDrafts } from "@/lib/outreach";

export type Letter = {
  message: Message;
  from: "them" | "you";
  channel: "email" | "linkedin";
  /** The channel changed since the letter before this one. */
  switched: boolean;
  /** Who wrote it and who approved it, beside the recruiter's name. */
  note: string;
};

/** Who wrote an outbound message, in the words the letter header uses. */
export function letterNote(m: Pick<Message, "speaker" | "channel">): string {
  if (m.speaker === "candidate") return "";
  if (m.channel === "linkedin") return m.speaker === "writer" ? "written by Writer, sent by you on LinkedIn" : "sent by you on LinkedIn";
  if (m.speaker === "writer") return "written by Writer, approved by you";
  return "";
}

export function letters(messages: readonly Message[]): Letter[] {
  let previous: Letter["channel"] | null = null;
  return history(messages).map((message) => {
    const channel = message.channel === "linkedin" ? "linkedin" : "email";
    const letter: Letter = {
      message,
      from: message.speaker === "candidate" ? "them" : "you",
      channel,
      switched: previous !== null && previous !== channel,
      note: letterNote(message),
    };
    previous = channel;
    return letter;
  });
}

/** When a letter was written: sent messages by `sent_at`, replies by when they arrived. */
export function letterTime(m: Pick<Message, "sent_at" | "created_at">): string {
  return m.sent_at ?? m.created_at;
}

/** The candidate's latest reply, whose reply card sits under the letters; null before they
    reply. */
export function latestReply(messages: readonly Message[]): Message | null {
  const replies = messages.filter((m) => m.speaker === "candidate" && (m.channel === "email" || m.channel === "linkedin"));
  return replies.length ? replies[replies.length - 1]! : null;
}

/** Drafts waiting for this person, leaving out the answer the reply card already shows. */
export function otherDrafts(messages: readonly Message[], answerId: string | null): Message[] {
  return waitingDrafts(messages).filter((m) => m.id !== answerId);
}

/** "Switched to LinkedIn", between two letters. */
export function switchLabel(channel: Letter["channel"]): string {
  return channel === "linkedin" ? "Switched to LinkedIn" : "Switched to email";
}
