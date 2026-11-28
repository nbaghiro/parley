import { describe, expect, it } from "vitest";

import type { Message } from "@/lib/api/conversation";

import { history, historyLine, historyWho, shortDate, waitingDrafts } from "./outreach";

function msg(over: Partial<Message>): Message {
  return { id: "m", search_id: "s1", channel: "email", speaker: "writer", body: "", cards: [], created_at: "2026-11-20T10:00:00Z", ...over };
}

const MESSAGES = [
  msg({ id: "sent", status: "sent", sent_at: "2026-11-18T10:00:00Z", subject: "Intro" }),
  msg({ id: "reply", speaker: "candidate", body: "Sounds good", status: null }),
  msg({ id: "draft", status: "draft" }),
  msg({ id: "approved", status: "approved" }),
  msg({ id: "failed", status: "failed" }),
  msg({ id: "note", channel: "linkedin", status: "draft" }),
  msg({ id: "chat", channel: "chat", speaker: "planner", status: null }),
];

describe("waitingDrafts and history", () => {
  it("splits drafts still to send from what went back and forth", () => {
    expect(waitingDrafts(MESSAGES).map((m) => m.id)).toEqual(["draft", "approved", "failed", "note"]);
    expect(history(MESSAGES).map((m) => m.id)).toEqual(["sent", "reply"]);
  });
});

describe("history rows", () => {
  it("reads the subject or the start of the body", () => {
    expect(historyLine({ subject: "Intro", body: "x" })).toBe("Intro");
    expect(historyLine({ subject: null, body: "Hi\n\nthere" })).toBe("Hi there");
    expect(historyLine({ subject: "", body: "x".repeat(100) }, 10)).toBe("xxxxxxxxx…");
  });

  it("names who wrote it and when", () => {
    expect(historyWho({ speaker: "candidate" }, "Maya")).toBe("Maya");
    expect(historyWho({ speaker: "writer" }, "Maya")).toBe("You");
    expect(shortDate("2026-11-18T10:00:00Z", new Date(2026, 10, 28))).toBe("Nov 18");
    expect(shortDate("2025-11-18T10:00:00Z", new Date(2026, 10, 28))).toBe("Nov 18, 2025");
    expect(shortDate(null)).toBe("");
  });
});
