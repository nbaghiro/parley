import { describe, expect, it } from "vitest";

import {
  LINKEDIN_NOTE_MAX,
  draftCan,
  draftEditErrors,
  draftKey,
  draftNeedsYou,
  draftStatusLine,
  draftTitle,
  draftVia,
  editArgs,
  emailNote,
  linkedinHref,
  noteCounter,
  toDraftData,
  whenLabel,
  type DraftData,
} from "./draft";

const NOW = new Date(2026, 10, 28, 10, 0); // Nov 28, 10:00 local

function draft(overrides: Partial<DraftData> = {}): DraftData {
  return {
    ...toDraftData(
      {
        message_id: "m1",
        search_id: "s1",
        candidate: { id: "c1", name: "Maya Okafor", fit: 92, linkedin: "https://www.linkedin.com/in/maya" },
        channel: "email",
        step: "Intro",
        from: "sam@example.com",
        subject: "Ledger work",
        body: "Hi Maya",
        status: "draft",
      },
      "message:m1",
    ),
    ...overrides,
  };
}

describe("toDraftData", () => {
  it("reads the card's fields", () => {
    const d = toDraftData(
      {
        message_id: "m1",
        search_id: "s1",
        candidate: { id: "c1", name: "Maya Okafor", fit: 91.6, linkedin: "linkedin.com/in/maya" },
        channel: "linkedin",
        step: "Note",
        from: null,
        to: null,
        subject: null,
        body: "Hi",
        status: "approved",
        due_at: "2026-11-28T15:00:00Z",
        opened_at: "2026-11-28T14:00:00Z",
        problem: "Daily limit reached",
      },
      "message:m1",
    );
    expect(d).toMatchObject({
      messageId: "m1",
      searchId: "s1",
      candidate: { id: "c1", name: "Maya Okafor", fit: 92, linkedin: "linkedin.com/in/maya" },
      channel: "linkedin",
      step: "Note",
      from: null,
      subject: "",
      status: "approved",
      dueAt: "2026-11-28T15:00:00Z",
      openedAt: "2026-11-28T14:00:00Z",
      problem: "Daily limit reached",
    });
  });

  it("falls back to sensible values for missing or unknown fields", () => {
    const d = toDraftData({ channel: "fax", status: "weird" }, "message:m9");
    expect(d.messageId).toBe("m9");
    expect(d.channel).toBe("email");
    expect(d.status).toBe("draft");
    expect(d.candidate.name).toBe("this person");
    expect(d.candidate.fit).toBeNull();
    expect(toDraftData(null, "message:m2").messageId).toBe("m2");
  });
});

describe("draftCan", () => {
  it("lets an email draft be approved, edited and discarded", () => {
    expect(draftCan(draft())).toEqual({ approve: true, edit: true, discard: true, copyOpen: false, markSent: false, cancel: false });
  });

  it("holds approval while Gmail isn't connected", () => {
    expect(draftCan(draft({ from: null })).approve).toBe(false);
  });

  it("lets an approved email be cancelled until it sends, and keeps a sent one fixed", () => {
    expect(draftCan(draft({ status: "approved" }))).toEqual({ approve: false, edit: false, discard: false, copyOpen: false, markSent: false, cancel: true });
    expect(draftCan(draft({ status: "sending" })).cancel).toBe(false);
    expect(draftCan(draft({ status: "sent" }))).toEqual({ approve: false, edit: false, discard: false, copyOpen: false, markSent: false, cancel: false });
  });

  it("never approves a LinkedIn note, and needs a safe profile URL to open it", () => {
    const note = draft({ channel: "linkedin" });
    expect(draftCan(note)).toEqual({ approve: false, edit: true, discard: true, copyOpen: true, markSent: true, cancel: false });
    expect(draftCan({ ...note, candidate: { ...note.candidate, linkedin: "javascript:alert(1)" } }).copyOpen).toBe(false);
    expect(draftCan({ ...note, status: "sent" }).markSent).toBe(false);
  });
});

describe("the API's flags", () => {
  it("win over the web app's own reading, except once a message has gone", () => {
    expect(draftCan({ ...draft(), allowed: { approve: false, edit: false } })).toMatchObject({ approve: false, edit: false, discard: true });
    expect(draftCan({ ...draft({ status: "sent" }), allowed: { edit: true } }).edit).toBe(false);
    // Never an approve on LinkedIn, or an opened profile that isn't LinkedIn's.
    const note = draft({ channel: "linkedin", candidate: { id: "c1", name: "Maya", fit: 90, linkedin: "https://evil.example", emailStatus: null } });
    expect(draftCan({ ...note, allowed: { approve: true, copyOpen: true } })).toMatchObject({ approve: false, copyOpen: false });
  });

  it("reads them from the card", () => {
    const d = toDraftData({ channel: "email", status: "draft", can_approve: false, can_edit: true, candidate: { email_status: "verified" } }, "message:m1");
    expect(d.allowed).toEqual({ approve: false, edit: true });
    expect(d.candidate.emailStatus).toBe("verified");
    expect(emailNote("verified")).toBe("verified");
    expect(emailNote("risky")).toBe("found, may bounce");
    expect(emailNote("found")).toBe("");
  });
});

describe("labels", () => {
  it("titles the card by step and channel", () => {
    expect(draftTitle(draft())).toBe("Intro email to Maya Okafor");
    expect(draftTitle(draft({ step: "" }))).toBe("Email to Maya Okafor");
    expect(draftTitle(draft({ step: "Intro email" }))).toBe("Intro email to Maya Okafor");
    expect(draftTitle(draft({ channel: "linkedin", step: "Note" }))).toBe("LinkedIn note to Maya Okafor");
    expect(draftTitle(draft({ channel: "linkedin", step: "" }))).toBe("LinkedIn note to Maya Okafor");
    expect(draftTitle(draft({ channel: "linkedin", step: "LinkedIn connect" }))).toBe("LinkedIn connect to Maya Okafor");
  });

  it("says where it goes out from", () => {
    expect(draftVia(draft())).toBe("from sam@example.com");
    expect(draftVia(draft({ from: null }))).toBe("Gmail not connected");
    expect(draftVia(draft({ channel: "linkedin" }))).toBe("you send it on LinkedIn");
  });

  it("formats when it sends relative to now", () => {
    expect(whenLabel(new Date(2026, 10, 28, 14, 30).toISOString(), NOW)).toBe("2:30 PM");
    expect(whenLabel(new Date(2026, 10, 29, 8, 30).toISOString(), NOW)).toBe("tomorrow at 8:30 AM");
    expect(whenLabel(new Date(2026, 11, 2, 8, 30).toISOString(), NOW)).toBe("Dec 2 at 8:30 AM");
    expect(whenLabel(new Date(2027, 0, 4, 9, 0).toISOString(), NOW)).toBe("Jan 4, 2027 at 9:00 AM");
    expect(whenLabel("not a date", NOW)).toBe("");
  });

  it("states where the draft is", () => {
    expect(draftStatusLine(draft(), NOW)).toEqual({ text: "Waiting for your approval", tone: "need" });
    expect(draftStatusLine(draft({ guard: "It mentions the salary range, which your guidance rules out." }), NOW)).toEqual({
      text: "Parley held this back for you to read. It mentions the salary range, which your guidance rules out.",
      tone: "need",
    });
    expect(draftStatusLine(draft({ from: null }), NOW)).toEqual({ text: "Connect Gmail in Settings to send this.", tone: "bad" });
    expect(draftStatusLine(draft({ problem: "Sam has sent 30 emails today, the daily limit." }), NOW).tone).toBe("bad");
    expect(draftStatusLine(draft({ status: "approved", dueAt: new Date(2026, 10, 28, 14, 30).toISOString() }), NOW).text).toBe("Approved. Sends at 2:30 PM. Cancel stops it.");
    expect(draftStatusLine(draft({ status: "approved", dueAt: new Date(2026, 10, 29, 8, 30).toISOString() }), NOW).text).toBe("Approved. Sends tomorrow at 8:30 AM. Cancel stops it.");
    expect(draftStatusLine(draft({ status: "approved", dueAt: new Date(2026, 10, 28, 9, 0).toISOString() }), NOW).text).toBe("Approved. Sending after a short grace period. Cancel stops it.");
    expect(draftStatusLine(draft({ status: "sent", sentAt: new Date(2026, 10, 28, 9, 5).toISOString() }), NOW)).toEqual({ text: "Sent at 9:05 AM", tone: "good" });
    expect(draftStatusLine(draft({ status: "sent", sentAt: new Date(2026, 10, 24, 9, 5).toISOString() }), NOW).text).toBe("Sent Nov 24 at 9:05 AM");
    expect(draftStatusLine(draft({ channel: "linkedin", status: "sent", sentAt: null }), NOW).text).toBe("Marked sent");
    expect(draftStatusLine(draft({ channel: "linkedin" }), NOW).text).toBe("You send this one on LinkedIn.");
    expect(draftStatusLine(draft({ channel: "linkedin", openedAt: new Date(2026, 10, 28, 9, 40).toISOString() }), NOW).text).toBe("Opened at 9:40 AM. Mark it sent once it's gone.");
    expect(draftStatusLine(draft({ status: "cancelled" }), NOW).text).toBe("Discarded. Nothing was sent.");
    expect(draftStatusLine(draft({ status: "sending" }), NOW).text).toBe("Sending now.");
    expect(draftStatusLine(draft({ status: "failed" }), NOW).tone).toBe("bad");
    expect(draftStatusLine(draft({ status: "failed" }), NOW).text).toBe("This didn't send. Check it and approve it again.");
    expect(draftStatusLine(draft({ status: "failed", problem: "Gmail didn't take it: Gmail answered 503." }), NOW)).toEqual({
      text: "Gmail didn't take it: Gmail answered 503.",
      tone: "bad",
    });
  });

  it("says what an approved email is waiting on", () => {
    const later = new Date(2026, 10, 28, 18, 30).toISOString();
    expect(draftStatusLine(draft({ status: "approved", dueAt: later, held: "quiet_hours" }), NOW).text).toBe("Approved. It's within your quiet hours. Sends at 6:30 PM. Cancel stops it.");
    expect(draftStatusLine(draft({ status: "approved", dueAt: later, held: "gmail_limit" }), NOW).text).toBe(
      "Approved. Gmail's sending limit for your account is reached, so Parley will try again later. Sends at 6:30 PM. Cancel stops it.",
    );
    expect(draftStatusLine(draft({ status: "approved", dueAt: later, held: "daily_limit" }), NOW).text).toBe("Approved. Today's sending limit is reached. Sends at 6:30 PM. Cancel stops it.");
    expect(draftStatusLine(draft({ status: "approved", dueAt: later, held: "address" }), NOW).text).toBe("Approved. Parley couldn't check the address yet. Sends at 6:30 PM. Cancel stops it.");
    expect(draftStatusLine(draft({ status: "approved", dueAt: later, held: "something new" }), NOW).text).toBe("Approved. Sends at 6:30 PM. Cancel stops it.");
    // Something that would stop it now comes before when it's due.
    expect(draftStatusLine(draft({ status: "approved", dueAt: later, held: "gmail", problem: "Gmail needs reconnecting in Settings before this can send." }), NOW)).toEqual({
      text: "Approved. Gmail needs reconnecting in Settings before this can send.",
      tone: "bad",
    });
  });

  it("is amber only while it waits on the recruiter", () => {
    expect(draftNeedsYou(draft())).toBe(true);
    expect(draftNeedsYou(draft({ status: "failed" }))).toBe(true);
    expect(draftNeedsYou(draft({ status: "approved" }))).toBe(false);
    expect(draftNeedsYou(draft({ status: "sent" }))).toBe(false);
  });
});

describe("editing", () => {
  it("needs a subject and a message for an email", () => {
    expect(draftEditErrors("email", { subject: " ", body: "" })).toEqual({
      subject: "Add a subject line.",
      body: "The message is empty. Write something or discard the draft.",
    });
    expect(draftEditErrors("email", { subject: "x".repeat(201), body: "Hi" }).subject).toBe("Keep the subject under 200 characters.");
    expect(draftEditErrors("email", { subject: "Hi", body: "Hello" })).toEqual({});
  });

  it("holds a LinkedIn note to LinkedIn's limit and ignores the subject", () => {
    expect(draftEditErrors("linkedin", { subject: "", body: "Hi Maya" })).toEqual({});
    expect(draftEditErrors("linkedin", { subject: "", body: "x".repeat(LINKEDIN_NOTE_MAX + 1) }).body).toBe(
      "LinkedIn notes are limited to 300 characters. This one has 301.",
    );
  });

  it("sends only what changed, trimmed", () => {
    const before = { subject: "Ledger work", body: "Hi Maya" };
    expect(editArgs("email", before, { subject: "Ledger work ", body: "Hi Maya" })).toBeNull();
    expect(editArgs("email", before, { subject: "Ledger work", body: " Hi Maya, quick one " })).toEqual({ body: "Hi Maya, quick one" });
    expect(editArgs("email", before, { subject: "New", body: "New body" })).toEqual({ subject: "New", body: "New body" });
    expect(editArgs("linkedin", before, { subject: "Ignored", body: "Hi Maya" })).toBeNull();
  });

  it("counts a LinkedIn note against the limit", () => {
    expect(noteCounter("  Hi Maya  ")).toEqual({ text: "7 of 300", over: false });
    expect(noteCounter("x".repeat(301)).over).toBe(true);
  });
});

describe("linkedinHref", () => {
  it("opens only https LinkedIn profiles", () => {
    expect(linkedinHref("https://www.linkedin.com/in/maya")).toBe("https://www.linkedin.com/in/maya");
    expect(linkedinHref("linkedin.com/in/maya")).toBe("https://linkedin.com/in/maya");
    expect(linkedinHref("http://ca.linkedin.com/in/maya")).toBe("https://ca.linkedin.com/in/maya");
    expect(linkedinHref("javascript:alert(1)")).toBeNull();
    expect(linkedinHref("https://linkedin.com.evil.example/in/maya")).toBeNull();
    expect(linkedinHref("https://evil.example/linkedin.com")).toBeNull();
    expect(linkedinHref("")).toBeNull();
    expect(linkedinHref(null)).toBeNull();
  });

  it("keys the card by message", () => {
    expect(draftKey("m1")).toBe("draft:message:m1");
  });
});
