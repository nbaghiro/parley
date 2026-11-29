import { describe, expect, it } from "vitest";

import {
  answerEditArgs,
  answerEditErrors,
  intentTone,
  replyCan,
  replyKey,
  replyNeedsYou,
  replyStatusLine,
  replyTitle,
  replyVia,
  toReplyData,
} from "./reply";

const NOW = new Date(2026, 10, 28, 10, 0);

const RAW = {
  message_id: "m9",
  search_id: "s1",
  search_title: "Senior Backend Engineer, Payments",
  candidate: { id: "c5", name: "Fatima Haddad", fit: 91.4, title: "Staff Engineer", company: "Lumen Pay", stage: "replied" },
  channel: "email",
  received_at: new Date(2026, 10, 28, 9, 38).toISOString(),
  subject: "Re: Payments at Northwind",
  body: "What does on-call look like?",
  intent: "question",
  summary: "She asked about on-call.",
  answer: { message_id: "m10", subject: "Re: Payments at Northwind", body: "One week in six.", status: "draft" },
  handoff: null,
};

describe("toReplyData", () => {
  it("reads the card's fields and works out that it's open", () => {
    const r = toReplyData(RAW, "message:m9");
    expect(r.messageId).toBe("m9");
    expect(r.candidate).toEqual({ id: "c5", name: "Fatima Haddad", fit: 91, role: "Staff Engineer at Lumen Pay", stage: "replied" });
    expect(r.intent).toBe("question");
    expect(r.answer?.messageId).toBe("m10");
    expect(r.state).toBe("open");
    expect(r.handoff).toBe("");
  });

  it("falls back to the ref and empty values for loose data", () => {
    const r = toReplyData({}, "message:m1");
    expect(r.messageId).toBe("m1");
    expect(r.candidate.name).toBe("This person");
    expect(r.intent).toBeNull();
    expect(r.answer).toBeNull();
    expect(r.channel).toBe("email");
  });

  it("reads a hand-off reason as a string or an object", () => {
    expect(toReplyData({ ...RAW, handoff: "asks about pay" }, "").handoff).toBe("asks about pay");
    expect(toReplyData({ ...RAW, handoff: { reason: "wants to reschedule" } }, "").handoff).toBe("wants to reschedule");
  });

  it("works out the state from the answer, the stage and the intent", () => {
    expect(toReplyData({ ...RAW, answer: { ...RAW.answer, status: "approved" } }, "").state).toBe("answered");
    expect(toReplyData({ ...RAW, answer: { ...RAW.answer, status: "sent" } }, "").state).toBe("answered");
    expect(toReplyData({ ...RAW, candidate: { ...RAW.candidate, stage: "handed_off" } }, "").state).toBe("taken_over");
    expect(toReplyData({ ...RAW, intent: "opt_out", answer: null }, "").state).toBe("closed");
    expect(toReplyData({ ...RAW, intent: "not_now", answer: null }, "").state).toBe("not_now");
    // What the API says wins.
    expect(toReplyData({ ...RAW, state: "not_now" }, "").state).toBe("not_now");
  });

  it("treats an empty draft answer as no answer", () => {
    expect(toReplyData({ ...RAW, answer: { body: "", status: "draft" } }, "").answer).toBeNull();
    expect(toReplyData({ ...RAW, answer: "Plain text answer" }, "").answer?.body).toBe("Plain text answer");
  });
});

describe("replyCan", () => {
  const open = toReplyData(RAW, "");

  it("allows everything while the reply is open with a drafted answer", () => {
    expect(replyCan(open)).toEqual({ send: true, edit: true, takeOver: true, notNow: true });
  });

  it("allows only taking over and not now without an answer, unless the API lets the recruiter write one", () => {
    expect(replyCan({ ...open, answer: null })).toEqual({ send: false, edit: false, takeOver: true, notNow: true });
    expect(replyCan({ ...open, answer: null, allowed: { edit: true, send: false } }).edit).toBe(true);
  });

  it("allows nothing once handled, whatever the API says", () => {
    for (const state of ["answered", "taken_over", "not_now", "closed"] as const) {
      expect(replyCan({ ...open, state, allowed: { send: true } })).toEqual({ send: false, edit: false, takeOver: false, notNow: false });
    }
  });

  it("lets the API's flags narrow what an open reply allows", () => {
    expect(replyCan({ ...open, allowed: { send: false } }).send).toBe(false);
  });

  it("offers no 'not now' to someone who declined or opted out", () => {
    expect(replyCan({ ...open, intent: "decline" }).notNow).toBe(false);
  });
});

describe("labels", () => {
  const r = toReplyData(RAW, "");

  it("titles and places the reply", () => {
    expect(replyTitle(r)).toBe("Fatima Haddad replied");
    expect(replyVia(r, NOW)).toBe("by email · 9:38 AM");
    expect(replyVia({ ...r, channel: "linkedin", receivedAt: null }, NOW)).toBe("on LinkedIn");
  });

  it("is amber only while open", () => {
    expect(replyNeedsYou(r)).toBe(true);
    expect(replyNeedsYou({ ...r, state: "answered" })).toBe(false);
  });

  it("colours the intent", () => {
    expect(intentTone("interested")).toBe("good");
    expect(intentTone("opt_out")).toBe("bad");
    expect(intentTone("question")).toBe("neutral");
  });

  it("says what's happening in the footer", () => {
    expect(replyStatusLine(r, NOW)).toEqual({ text: "Follow-ups to Fatima are paused while you reply", tone: "need" });
    expect(replyStatusLine({ ...r, handoff: "asks about pay", answer: null }, NOW).text).toBe("Handed to you because Fatima asks about pay.");
    expect(replyStatusLine({ ...r, otherSender: "sam@lumen.example", answer: null }, NOW)).toEqual({
      text: "This came from sam@lumen.example, not Fatima, so Parley didn't act on it. Write an answer, or take over.",
      tone: "need",
    });
    expect(replyStatusLine({ ...r, answer: null }, NOW).text).toBe("Parley didn't draft an answer. Write one here, or take over and reply to Fatima yourself.");
    expect(replyStatusLine({ ...r, state: "taken_over" }, NOW).text).toBe("You took over. Parley stopped follow-ups to Fatima and won't answer for you.");
    expect(replyStatusLine({ ...r, state: "not_now" }, NOW).text).toBe("Marked not now. Parley won't follow up with Fatima.");
    const due = new Date(2026, 10, 28, 10, 30).toISOString();
    expect(replyStatusLine({ ...r, state: "answered", answer: { ...r.answer!, status: "approved", dueAt: due } }, NOW).text).toBe("Approved. Sends at 10:30 AM.");
    const sent = new Date(2026, 10, 28, 9, 50).toISOString();
    expect(replyStatusLine({ ...r, state: "answered", answer: { ...r.answer!, status: "sent", sentAt: sent } }, NOW)).toEqual({ text: "Answer sent at 9:50 AM", tone: "good" });
    expect(replyStatusLine({ ...r, problem: "Gmail needs reconnecting." }, NOW).tone).toBe("bad");
    // On LinkedIn the recruiter sends the answer and marks it sent.
    expect(replyStatusLine({ ...r, channel: "linkedin" }, NOW)).toEqual({ text: "Copy the answer, send it to Fatima on LinkedIn, then mark it sent.", tone: "need" });
    expect(replyStatusLine({ ...r, channel: "linkedin", state: "answered", answer: { ...r.answer!, status: "sent", sentAt: sent } }, NOW).text).toBe(
      "Answer marked sent on LinkedIn at 9:50 AM",
    );
    expect(replyStatusLine({ ...r, answer: null, readingFailed: true }, NOW).text).toMatch(/^Parley couldn't read this reply\./);
    const held = { ...r.answer!, status: "approved" as const, dueAt: due, held: "quiet_hours" };
    expect(replyStatusLine({ ...r, state: "answered", answer: held }, NOW).text).toBe("Approved. It's within your quiet hours. Sends at 10:30 AM.");
  });
});

describe("editing the answer", () => {
  it("needs a body and a subject that isn't too long", () => {
    expect(answerEditErrors({ subject: "", body: "  " }).body).toMatch(/empty/);
    expect(answerEditErrors({ subject: "x".repeat(201), body: "ok" }).subject).toMatch(/under 200/);
    expect(answerEditErrors({ subject: "", body: "ok" })).toEqual({});
  });

  it("sends only what changed", () => {
    const before = { subject: "Re: Hi", body: "Hello" };
    expect(answerEditArgs("email", before, { subject: "Re: Hi", body: "Hello " })).toBeNull();
    expect(answerEditArgs("email", before, { subject: "Re: Hi", body: " Hi there " })).toEqual({ body: "Hi there" });
    expect(answerEditArgs("email", before, { subject: "Re: Hello", body: "Hello" })).toEqual({ subject: "Re: Hello" });
    expect(answerEditArgs("linkedin", before, { subject: "Other", body: "Hello" })).toBeNull();
  });

  it("keys the card by the inbound message", () => {
    expect(replyKey("m9")).toBe("reply:message:m9");
  });
});
