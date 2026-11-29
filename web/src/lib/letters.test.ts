import { describe, expect, it } from "vitest";

import type { Message } from "@/lib/api/conversation";

import { latestReply, letterNote, letterTime, letters, otherDrafts, switchLabel } from "./letters";

let n = 0;
function msg(over: Partial<Message>): Message {
  n += 1;
  return {
    id: `m${n}`,
    search_id: "s1",
    candidate_id: "c1",
    channel: "email",
    speaker: "writer",
    subject: null,
    body: "Hello",
    cards: [],
    status: "sent",
    sent_at: `2026-11-2${n}T10:00:00Z`,
    created_at: `2026-11-2${n}T09:00:00Z`,
    ...over,
  };
}

describe("letters", () => {
  const intro = msg({ subject: "Payments at Northwind" });
  const note = msg({ channel: "linkedin" });
  const reply = msg({ speaker: "candidate", status: null, sent_at: null, body: "Tell me more" });
  const answer = msg({ status: "draft", sent_at: null, subject: "Re: Payments at Northwind" });
  const followUp = msg({ status: "draft", sent_at: null });
  const all = [intro, note, reply, answer, followUp];

  it("lists sent messages and replies, marking channel switches", () => {
    const list = letters(all);
    expect(list.map((l) => [l.message.id, l.from, l.channel, l.switched])).toEqual([
      [intro.id, "you", "email", false],
      [note.id, "you", "linkedin", true],
      [reply.id, "them", "email", true],
    ]);
  });

  it("says who wrote what", () => {
    expect(letterNote({ speaker: "writer", channel: "email" })).toBe("written by Writer, approved by you");
    expect(letterNote({ speaker: "writer", channel: "linkedin" })).toBe("written by Writer, sent by you on LinkedIn");
    expect(letterNote({ speaker: "candidate", channel: "email" })).toBe("");
    expect(letterNote({ speaker: "user", channel: "email" })).toBe("");
  });

  it("finds the latest reply and the drafts other than its answer", () => {
    expect(latestReply(all)?.id).toBe(reply.id);
    expect(latestReply([intro])).toBeNull();
    expect(otherDrafts(all, answer.id).map((m) => m.id)).toEqual([followUp.id]);
    expect(otherDrafts(all, null).map((m) => m.id)).toEqual([answer.id, followUp.id]);
  });

  it("times a letter by when it was sent, or when a reply arrived", () => {
    expect(letterTime(intro)).toBe(intro.sent_at);
    expect(letterTime(reply)).toBe(reply.created_at);
    expect(switchLabel("linkedin")).toBe("Switched to LinkedIn");
    expect(switchLabel("email")).toBe("Switched to email");
  });
});
