/* Card fixtures for the component tests: every card type in the states worth looking at, typed
   against the API's schema so a fixture that drifts from it fails tsc. The plan's brief mirrors
   the drafting demo account (api/app/demo.py). */

import { render } from "@testing-library/react";
import { createElement } from "react";
import { vi } from "vitest";

import { CardView } from "@/cards/registry";
import type { Brief, CardOf, CardOut, CardType } from "@/lib/api/conversation";
import type { Rules } from "@/lib/rules";

const AT = "2026-11-27T15:12:00Z";

export const PLAN_BRIEF: Brief = {
    role: {
        value: {
            title: "Senior Backend Engineer, Payments",
            company: "Northwind",
            location: "Toronto or remote in Canada",
            level: "Senior",
            salary: "$170k to $195k CAD",
        },
        by: "parley",
        at: AT,
    },
    objective: {
        value: "Hire one engineer to own the ledger and payouts services this quarter.",
        by: "parley",
        at: AT,
    },
    criteria: {
        value: {
            must: ["Payments or ledger systems", "Go or Java", "6+ years backend"],
            nice: ["Postgres at scale", "Mentoring"],
            titles: ["Senior Backend Engineer", "Staff Engineer", "Backend Lead"],
            companies: [],
            locations: ["Toronto", "Remote, Canada"],
            exclude: ["Current Northwind employees"],
        },
        by: "parley",
        at: AT,
    },
    rubric: {
        value: [
            { line: "Payments or ledger experience", detail: "", weight: 35 },
            { line: "Go or Java in production", detail: "", weight: 25 },
            { line: "Seniority and scope", detail: "", weight: 25 },
            { line: "Location fit", detail: "", weight: 15 },
        ],
        by: "parley",
        at: AT,
    },
    line: { value: 80, by: "you", at: AT },
    guidance: { value: ["Never mention the salary range."], by: "you", at: AT },
    source: {
        value: { kind: "paste", text: "Senior Backend Engineer, Payments...", file: null },
        by: null,
        at: null,
    },
};

const EMPTY_BRIEF: Brief = {
    role: {
        value: { title: "", company: "", location: "", level: "", salary: "" },
        by: null,
        at: null,
    },
    objective: { value: "", by: null, at: null },
    criteria: {
        value: { must: [], nice: [], titles: [], companies: [], locations: [], exclude: [] },
        by: null,
        at: null,
    },
    rubric: { value: [], by: null, at: null },
    line: { value: 80, by: null, at: null },
    guidance: { value: [], by: null, at: null },
    source: { value: { kind: "paste", text: "", file: null }, by: null, at: null },
};

const JD = `Senior Backend Engineer, Payments
Northwind · Toronto or remote in Canada

You'll own the ledger and payouts services that move money for 2 million small businesses.
We work in Go and Postgres, deploy many times a day, and share on-call across the team.

What you'll do
- Design and run the double-entry ledger
- Build payout scheduling and reconciliation`;

/** The rules a new account starts with, signed by Avery in Toronto. */
export function fixtureRules(): Rules {
    return {
        autonomy: "intros",
        target: 20,
        sequence: [
            { day: 0, channel: "email", label: "Intro", inmail: false },
            { day: 3, channel: "email", label: "Follow-up", inmail: false },
            { day: 7, channel: "linkedin", label: "Note", inmail: false },
        ],
        answers: ["not_now", "question", "opt_out"],
        handoff: ["asks about pay", "asks about visas or terms", "asks to speak to a person"],
        daily_limit: 40,
        quiet_hours: { from: "19:00", to: "08:00", tz: "America/Toronto" },
        exclude: { companies: [], domains: [] },
        footer: { name: "Avery Chen", address: "" },
        brief_at: "07:00",
        credits: 500,
    };
}

const keyed = <T extends CardOut["type"]>(type: T, ref: string) => ({
    type,
    ref,
    key: `${type}:${ref}`,
});

/** A plan card for search `id`, with the demo brief unless `fields` says otherwise. */
export function fixturePlan(id: string, fields: Partial<CardOf<"plan">> = {}): CardOf<"plan"> {
    return {
        ...keyed("plan", `search:${id}`),
        search_id: id,
        title: "Senior Backend Engineer, Payments",
        status: "draft",
        brief: PLAN_BRIEF,
        rules: {
            answers: null,
            autonomy: null,
            credits: null,
            handoff: null,
            sequence: null,
            target: null,
        },
        effective: fixtureRules(),
        missing: [],
        can_start: true,
        ...fields,
    };
}

function proposal(id: string, fields: Partial<CardOf<"proposal">>): CardOf<"proposal"> {
    return {
        ...keyed("proposal", `decision:${id}`),
        decision_id: id,
        search_id: "fixture-live",
        search_title: "Senior Backend Engineer, Payments",
        change: {},
        why: "",
        status: "open",
        accepted: null,
        created_at: AT,
        can_accept: true,
        can_dismiss: true,
        notes: [],
        ...fields,
    };
}

type PersonRow = CardOf<"people">["rows"][number];

const MAYA_ROW: PersonRow = {
    candidate_id: "fixture-maya",
    name: "Maya Okafor",
    title: "Staff Engineer, Payments",
    company: "Lumen Pay",
    years: 9,
    location: "Toronto",
    fit: 92,
    proposed: true,
    reason: "Led the move from nightly batch to real-time settlement on a Go ledger.",
    stage: "new",
    contacted: false,
    reach: {
        email: null,
        email_status: "missing",
        emails: [],
        linkedin: "https://www.linkedin.com/in/maya-okafor",
    },
    created_at: AT,
    can_approve: true,
    left_out: null,
};

const PEOPLE_ROWS: PersonRow[] = [
    MAYA_ROW,
    {
        candidate_id: "fixture-daniel",
        name: "Daniel Reyes",
        title: "Senior Backend Engineer",
        company: "Brightledger",
        years: 7,
        location: "Remote",
        fit: 87,
        proposed: true,
        reason: "Seven years on payouts and reconciliation in Java; no Go yet.",
        stage: "new",
        contacted: false,
        reach: {
            email: "daniel@brightledger.example",
            email_status: "verified",
            emails: [{ email: "daniel@brightledger.example", kind: "work", status: "verified" }],
            linkedin: "https://www.linkedin.com/in/daniel-reyes",
        },
        created_at: AT,
        can_approve: true,
        left_out: null,
    },
    {
        candidate_id: "fixture-priya",
        name: "Priya Natarajan",
        title: "Backend Lead, Fintech",
        company: "Coastline",
        years: 8,
        location: "Vancouver",
        fit: 84,
        proposed: true,
        reason: "Leads a payments team of five; Vancouver, open to remote.",
        stage: "new",
        contacted: false,
        reach: {
            email: null,
            email_status: "missing",
            emails: [],
            linkedin: "https://www.linkedin.com/in/priya-natarajan",
        },
        created_at: AT,
        can_approve: true,
        left_out: null,
    },
    {
        candidate_id: "fixture-kwame",
        name: "Kwame Mensah",
        title: "Staff Engineer",
        company: "Trellis Payments",
        years: 10,
        location: "Toronto",
        fit: 81,
        proposed: true,
        reason: "Card issuing and ledgers at Trellis; strongest on scope, lighter on Go.",
        stage: "new",
        contacted: false,
        reach: { email: null, email_status: "missing", emails: [], linkedin: null },
        created_at: AT,
        can_approve: true,
        left_out: null,
    },
];

const NO_COUNTS = {
    all: 0,
    approved: 0,
    contacted: 0,
    declined: 0,
    bounced: 0,
    new: 0,
    proposed: 0,
    skipped: 0,
};

function people(id: string, fields: Partial<CardOf<"people">>): CardOf<"people"> {
    return {
        ...keyed("people", `search:${id}:proposed`),
        search_id: id,
        search_title: "Senior Backend Engineer, Payments",
        search_status: "running",
        filter: "proposed",
        counts: NO_COUNTS,
        limit: 4,
        line: 80,
        total: 0,
        rows: [],
        ...fields,
    };
}

const MAYA: CardOf<"person"> = {
    ...keyed("person", "candidate:fixture-maya"),
    candidate_id: "fixture-maya",
    person_id: "fixture-person-maya",
    search_id: "fixture-live",
    search_title: "Senior Backend Engineer, Payments",
    search_status: "running",
    name: "Maya Okafor",
    profile: {
        title: "Staff Engineer, Payments",
        company: "Lumen Pay",
        location: "Toronto",
        years: 9,
        summary:
            "Staff engineer on Lumen Pay's ledger. Led the move from nightly batch to real-time settlement.",
        skills: ["Go", "Postgres", "Kafka", "Double-entry ledgers"],
        career: [
            {
                from: "2021",
                to: null,
                title: "Staff Engineer, Payments",
                company: "Lumen Pay",
                detail: "Real-time settlement on the treasury ledger.",
            },
            {
                from: "2018",
                to: "2021",
                title: "Senior Software Engineer",
                company: "Lumen Pay",
                detail: "Payout reliability and idempotency keys.",
            },
            {
                from: "2015",
                to: "2018",
                title: "Backend Developer",
                company: "Shopify",
                detail: "Order and inventory services in Ruby, later Go.",
            },
        ],
    },
    origin: {
        kind: "pdl",
        fetched_at: AT,
        basis: "legitimate_interest",
        file: null,
        key_owner: "parley",
        provider_id: null,
    },
    verdicts: [
        {
            line: "Payments or ledger experience",
            result: "met",
            evidence: "Runs the ledger at Lumen Pay",
            weight: 35,
        },
        { line: "Go or Java in production", result: "met", evidence: "Go since 2017", weight: 25 },
        {
            line: "Seniority and scope",
            result: "met",
            evidence: "Staff engineer, leads settlement",
            weight: 25,
        },
        {
            line: "Location fit",
            result: "partial",
            evidence: "Toronto, prefers remote",
            weight: 15,
        },
    ],
    stage: "new",
    fit: 92,
    line: 80,
    proposed: true,
    reason: "She has built the thing this role owns: a Go ledger that settles in real time, at a company of similar size.",
    reach: {
        email: null,
        email_status: "missing",
        emails: [],
        linkedin: "https://www.linkedin.com/in/maya-okafor",
    },
    can_approve: true,
    can_skip: true,
    can_undo: false,
    can_resolve: false,
    can_log_reply: false,
    can_pause: false,
    can_resume: false,
    can_send_now: false,
    can_cancel: false,
    can_take_over: false,
    next_step: null,
    next_step_line: "",
    waiting_message_id: null,
    paused: false,
    do_not_contact: null,
    handoff_why: null,
    decision_id: null,
    created_at: AT,
};

const TOMAS: CardOf<"person"> = {
    ...MAYA,
    ...keyed("person", "candidate:fixture-tomas"),
    candidate_id: "fixture-tomas",
    person_id: "fixture-person-tomas",
    name: "Tomás Alvarez",
    profile: {
        ...MAYA.profile,
        title: "Senior Software Engineer",
        company: "Harbour Bank",
        years: 6,
        career: [],
    },
    origin: { ...MAYA.origin, kind: "export" },
    stage: "contacted",
    fit: 84,
    proposed: false,
    can_approve: false,
    can_skip: false,
    can_undo: false,
    reason: "",
    reach: {
        email: "tomas.alvarez@gmail.com",
        email_status: "verified",
        emails: [
            { email: "tomas.alvarez@gmail.com", kind: "personal", status: "verified" },
            { email: "tomas.alvarez@example.com", kind: "work", status: "found" },
        ],
        linkedin: null,
    },
};

const DRAFT_INTRO: CardOf<"draft"> = {
    ...keyed("draft", "message:fixture-intro"),
    message_id: "fixture-intro",
    search_id: "fixture-live",
    candidate: {
        id: "fixture-maya",
        name: "Maya Okafor",
        fit: 92,
        linkedin: "https://www.linkedin.com/in/maya-okafor-fixture",
        email_status: "found",
    },
    channel: "email",
    inmail: false,
    step: "Intro",
    step_number: 1,
    author: "parley",
    from: "sam.patel@example.com",
    to: "maya.okafor@lumenpay.example",
    subject: "Ledger work at Northwind",
    body: "Hi Maya,\n\nYour work moving Lumen Pay's ledger to real-time settlement is close to what Northwind's payments team starts next quarter.\n\nWould you be open to a 20-minute call next week?\n\nSam",
    status: "draft",
    due_at: null,
    sent_at: null,
    problem: "",
    held: null,
    held_reason: null,
    guard: null,
    decision_id: null,
    created_at: AT,
    can_approve: true,
    can_edit: true,
    can_discard: true,
    discard_skips: true,
    can_copy_open: false,
    can_mark_sent: false,
    can_cancel: false,
};

function draft(id: string, fields: Partial<CardOf<"draft">>): CardOf<"draft"> {
    return { ...DRAFT_INTRO, ...keyed("draft", `message:${id}`), message_id: id, ...fields };
}

const LIVE_BRIEF: Brief = {
    ...PLAN_BRIEF,
    role: {
        ...PLAN_BRIEF.role,
        value: { ...PLAN_BRIEF.role.value, title: "Data Engineer", salary: "" },
    },
};

const REPLY_ANSWER: NonNullable<CardOf<"reply">["answer"]> = {
    message_id: "fixture-answer",
    channel: "email",
    subject: "Re: Senior backend role on payments at Northwind",
    body: "Hi Fatima, good question. The team runs a one-week rotation every six weeks with a secondary, and last quarter averaged about two pages a week. Would Tuesday at 2pm or Wednesday at 11am work for a call?",
    status: "draft",
    due_at: null,
    sent_at: null,
    from: "avery@northwind.example",
    held: null,
    held_reason: null,
};

const REPLY_QUESTION: CardOf<"reply"> = {
    ...keyed("reply", "message:fixture-reply"),
    message_id: "fixture-reply",
    search_id: "fixture-live",
    search_title: "Senior Backend Engineer, Payments",
    candidate: {
        id: "fixture-fatima",
        name: "Fatima Haddad",
        fit: 91,
        title: "Staff Engineer",
        company: "Lumen Pay",
        stage: "replied",
        email: "fatima@lumenpay.example",
        linkedin: null,
    },
    channel: "email",
    received_at: "2026-11-27T14:38:00Z",
    subject: "Re: Senior backend role on payments at Northwind",
    body: "I'm interested in hearing more. Before a call, can you tell me what on-call looks like for the team? I'm coming off a rough rotation.",
    intent: "question",
    summary:
        "Fatima is interested and asked about on-call before a call. Parley answered from the brief.",
    answer: REPLY_ANSWER,
    state: "open",
    problem: "",
    decision_id: null,
    created_at: AT,
    can_send_answer: true,
    can_edit_answer: true,
    can_take_over: true,
    can_not_now: true,
};

function reply(id: string, fields: Partial<CardOf<"reply">>): CardOf<"reply"> {
    return { ...REPLY_QUESTION, ...keyed("reply", `message:${id}`), message_id: id, ...fields };
}

/** Twelve days ending on the day of `AT`, oldest first, as the stats card sends them. */
const TREND_DATES = Array.from({ length: 12 }, (_, i) =>
    new Date(Date.UTC(2026, 10, 16 + i)).toISOString().slice(0, 10),
);

export const FIXTURES: { title: string; note: string; card: CardOut }[] = [
    {
        title: "Plan, draft",
        note: "A plan waiting to be started. Each section can be edited; Start search runs start.",
        card: fixturePlan("fixture-draft", {}),
    },
    {
        title: "Plan, running",
        note: "After Start: the footer shows the status instead of the button.",
        card: fixturePlan("fixture-live", {
            title: "Data Engineer",
            status: "running",
            brief: LIVE_BRIEF,
            can_start: false,
        }),
    },
    {
        title: "Plan, not ready",
        note: "A new draft before Parley has read a description. Start waits for what sourcing needs.",
        card: fixturePlan("fixture-empty", {
            title: "New search",
            brief: EMPTY_BRIEF,
            missing: ["Add the job title.", "Add at least one rubric line."],
            can_start: false,
        }),
    },
    {
        title: "File",
        note: "An attached job description with its first lines. Open loads the rest.",
        card: {
            ...keyed("file", "file:fixture-jd"),
            file_key: "fixture-jd",
            name: "Senior Backend Engineer, Payments.pdf",
            content_type: "application/pdf",
            size: 48213,
            pages: 2,
            lines: JD.split("\n")
                .filter((l) => l.trim())
                .slice(0, 4),
            text: null,
            url: null,
        },
    },
    {
        title: "Suggestion, rubric",
        note: "A change Parley suggests from what the recruiter skipped. Accept applies it; Dismiss leaves the plan as it is.",
        card: proposal("fixture-proposal", {
            change: {
                rubric: [
                    { line: "Payments or ledger experience", detail: "", weight: 45 },
                    { line: "Go or Java in production", detail: "", weight: 25 },
                ],
            },
            why: "You skipped 9 of the last 12 people without payments experience.",
        }),
    },
    {
        title: "Suggestion, answered",
        note: "After the recruiter accepted it.",
        card: proposal("fixture-proposal-done", {
            change: { line: 75 },
            why: "No one has replied in 7 days. A lower fit line widens the pool.",
            status: "resolved",
            accepted: true,
            can_accept: false,
            can_dismiss: false,
        }),
    },
    {
        title: "Resume, after a lifted exclusion",
        note: "The people an exclusion had stopped, after the recruiter removed it. Resume picks them up where they stopped; Dismiss leaves them.",
        card: {
            ...keyed("resume", "decision:fixture-resume"),
            type: "resume",
            decision_id: "fixture-resume",
            people: [
                {
                    candidate_id: "fixture-maya",
                    name: "Maya Okafor",
                    company: "Lumen Pay",
                    search_id: "fixture-live",
                    search_title: "Senior Backend Engineer, Payments",
                    stage: "approved",
                },
                {
                    candidate_id: "fixture-dan",
                    name: "Dan Ray",
                    company: "Lumen Pay",
                    search_id: "fixture-live",
                    search_title: "Senior Backend Engineer, Payments",
                    stage: "contacted",
                },
            ],
            status: "open",
            resumed: null,
            created_at: AT,
            can_resume: true,
            can_dismiss: true,
        },
    },
    {
        title: "People, proposed",
        note: "People at or above the fit line, waiting for approval. Select some or all, then approve or skip them.",
        card: people("fixture-live", { total: 6, rows: PEOPLE_ROWS }),
    },
    {
        title: "People, none waiting",
        note: "Everyone proposed has been approved or skipped.",
        card: people("fixture-empty", {}),
    },
    {
        title: "Person, proposed",
        note: "One candidate with the evidence for each rubric line. Approve and Skip change the stage.",
        card: MAYA,
    },
    {
        title: "Person, contacted",
        note: "After the intro went out: no approve or skip, only the details.",
        card: TOMAS,
    },
    {
        title: "Connection, Gmail",
        note: "Gmail stopped accepting Parley's access. The fix leaves for Google's consent screen and comes back here.",
        card: {
            ...keyed("connection", "connection:gmail"),
            provider: "gmail",
            name: "Gmail",
            handle: "avery@northwind.example",
            status: "failed",
            failure: "Google stopped accepting Parley's access.",
            checked_at: AT,
        },
    },
    {
        title: "Draft, intro email",
        note: "An intro waiting for approval. Approve and send hands it to the worker; Edit changes the subject and message.",
        card: DRAFT_INTRO,
    },
    {
        title: "Draft, approved",
        note: "Approved during quiet hours: it sends when they end, and can be cancelled until then.",
        card: draft("fixture-approved", {
            status: "approved",
            due_at: new Date(Date.now() + 14 * 3600_000).toISOString(),
            can_approve: false,
            can_edit: false,
            can_discard: false,
            can_cancel: true,
        }),
    },
    {
        title: "Draft, held",
        note: "Approved, and held by a send check until it can go: here, quiet hours.",
        card: draft("fixture-held", {
            status: "approved",
            held: "quiet_hours",
            held_reason: "It's within your quiet hours, so this goes at 8:00 AM.",
            due_at: new Date(Date.now() + 10 * 3600_000).toISOString(),
            can_approve: false,
            can_edit: false,
            can_discard: false,
            can_cancel: true,
        }),
    },
    {
        title: "Draft, failed",
        note: "The worker couldn't send it. The reason shows in red, and it can be approved again once nothing stands in the way.",
        card: draft("fixture-failed", {
            status: "failed",
            problem: "Gmail didn't take it: Gmail answered 503.",
        }),
    },
    {
        title: "Draft, Gmail not connected",
        note: "Nothing can send until Gmail is connected, so Approve waits.",
        card: draft("fixture-nogmail", { from: null, can_approve: false }),
    },
    {
        title: "Draft, LinkedIn note",
        note: "Parley never sends on LinkedIn. Copy and open puts the note on the clipboard and opens the profile; I sent it records it.",
        card: draft("fixture-linkedin", {
            candidate: {
                id: "fixture-daniel",
                name: "Daniel Reyes",
                fit: 87,
                linkedin: "https://www.linkedin.com/in/daniel-reyes-fixture",
                email_status: "missing",
            },
            channel: "linkedin",
            inmail: false,
            step: "Note",
            from: null,
            to: null,
            subject: "",
            body: "Hi Daniel, I recruit for Northwind's payments team. Your reconciliation work at Brightledger is close to what they're building. Open to connecting?",
            can_approve: false,
            can_copy_open: true,
            can_mark_sent: true,
        }),
    },
    {
        title: "Draft, sent",
        note: "After the worker sent it: the message as it went out, with no actions.",
        card: draft("fixture-sent", {
            status: "sent",
            sent_at: "2026-11-24T14:05:00Z",
            can_approve: false,
            can_edit: false,
            can_discard: false,
        }),
    },
    {
        title: "Reply, with an answer drafted",
        note: "A question Parley can answer from the brief. Send answer approves the draft and the worker sends it on the same thread.",
        card: REPLY_QUESTION,
    },
    {
        title: "Reply, no answer drafted",
        note: "Parley left this one to the recruiter, so there's no answer yet. Write one, take over, or mark it not now.",
        card: reply("fixture-handoff", {
            candidate: {
                ...REPLY_QUESTION.candidate,
                id: "fixture-hannah",
                name: "Hannah Lee",
                fit: 84,
                title: "Senior Software Engineer",
                company: "Brightledger",
            },
            body: "Thanks for reaching out. What's the salary range for this one?",
            summary: "Hannah asked about pay before agreeing to a call.",
            answer: null,
            can_send_answer: false,
        }),
    },
    {
        title: "Reply, answered",
        note: "After the answer went out: the reply and the answer as sent, with no actions.",
        card: reply("fixture-answered", {
            intent: "interested",
            state: "answered",
            answer: { ...REPLY_ANSWER, status: "sent", sent_at: "2026-11-27T16:40:00Z" },
            can_send_answer: false,
            can_edit_answer: false,
            can_take_over: false,
            can_not_now: false,
        }),
    },
    {
        title: "Reply, opted out",
        note: "Someone asked not to be contacted: their address is blocked and there's nothing to answer.",
        card: reply("fixture-optout", {
            body: "Please remove me from your list.",
            intent: "opt_out",
            summary: "Fatima asked not to be contacted again.",
            answer: null,
            state: "closed",
            can_send_answer: false,
            can_edit_answer: false,
            can_take_over: false,
            can_not_now: false,
        }),
    },
    {
        title: "Needs you, waiting",
        note: "The morning brief's count of what's waiting, one line each. Start review and Open go to Needs you.",
        card: {
            ...keyed("needs", "user:fixture-user"),
            search_id: null,
            search_title: null,
            total: 21,
            groups: [
                {
                    key: "handoffs",
                    label: "Handed to you",
                    count: 1,
                    line: "Tomás Alvarez",
                    first: "person:candidate:fixture-tomas",
                },
                {
                    key: "replies",
                    label: "Replies",
                    count: 1,
                    line: "Fatima Haddad: asked about on-call",
                    first: "reply:message:fixture-reply",
                },
                {
                    key: "drafts",
                    label: "Messages to approve",
                    count: 3,
                    line: "For Priya, Marcus and Elena",
                    first: "draft:message:fixture-draft",
                },
                {
                    key: "people",
                    label: "People to review",
                    count: 12,
                    line: "In Senior Backend Engineer, Payments and Engineering Manager, Fraud",
                    first: "person:candidate:fixture-daniel",
                },
                {
                    key: "proposals",
                    label: "Suggestions",
                    count: 3,
                    line: "Raise the weight on payments experience",
                    first: "proposal:decision:fixture-proposal",
                },
                {
                    key: "connections",
                    label: "Connections",
                    count: 1,
                    line: "Gmail needs reconnecting",
                    first: "connection:connection:gmail",
                },
            ],
        },
    },
    {
        title: "Needs you, nothing waiting",
        note: "Nothing waits on the recruiter: no amber, and no review to start.",
        card: {
            ...keyed("needs", "user:fixture-quiet"),
            search_id: null,
            search_title: null,
            total: 0,
            groups: [
                { key: "handoffs", label: "Handed to you", count: 0, line: "", first: null },
                { key: "replies", label: "Replies", count: 0, line: "", first: null },
                { key: "drafts", label: "Messages to approve", count: 0, line: "", first: null },
                { key: "people", label: "People to review", count: 0, line: "", first: null },
                { key: "proposals", label: "Suggestions", count: 0, line: "", first: null },
                { key: "connections", label: "Connections", count: 0, line: "", first: null },
            ],
        },
    },
    {
        title: "Stats, one search",
        note: "A search's funnel, its reply rate and replies per day over the last 12 days.",
        card: {
            ...keyed("stats", "search:fixture-live"),
            scope: "search",
            search_id: "fixture-live",
            title: "Senior Backend Engineer, Payments",
            status: "running",
            since: "2026-11-03T14:00:00Z",
            funnel: {
                sourced: 214,
                qualified: 61,
                contacted: 41,
                replied: 12,
                interested: 5,
                handed_off: 2,
            },
            reply_rate: 29,
            days: TREND_DATES,
            trend: [0, 1, 0, 2, 1, 1, 3, 0, 2, 1, 0, 1],
            sent_trend: [3, 4, 2, 5, 3, 4, 6, 2, 4, 3, 2, 3],
            today: { sent: 3, replies: 1, added: 6 },
            searches: [],
        },
    },
    {
        title: "Stats, every search",
        note: "The recruiter's pipeline across searches, with a row per search that opens it.",
        card: {
            ...keyed("stats", "user:fixture-user"),
            scope: "user",
            search_id: null,
            title: "All searches",
            status: null,
            since: "2026-10-20T14:00:00Z",
            funnel: {
                sourced: 402,
                qualified: 98,
                contacted: 66,
                replied: 17,
                interested: 7,
                handed_off: 3,
            },
            reply_rate: 26,
            days: TREND_DATES,
            trend: [1, 2, 0, 3, 1, 2, 4, 1, 2, 2, 0, 1],
            sent_trend: [5, 6, 4, 7, 5, 6, 8, 4, 6, 5, 3, 4],
            today: { sent: 4, replies: 1, added: 9 },
            searches: [
                {
                    search_id: "fixture-live",
                    title: "Senior Backend Engineer, Payments",
                    status: "running",
                    funnel: {
                        sourced: 214,
                        qualified: 61,
                        contacted: 41,
                        replied: 12,
                        interested: 5,
                        handed_off: 2,
                    },
                    reply_rate: 29,
                    trend: [0, 1, 0, 2, 1, 1, 3, 0, 2, 1, 0, 1],
                },
                {
                    search_id: "fixture-paused",
                    title: "Product Designer",
                    status: "paused",
                    funnel: {
                        sourced: 188,
                        qualified: 37,
                        contacted: 25,
                        replied: 5,
                        interested: 2,
                        handed_off: 1,
                    },
                    reply_rate: 20,
                    trend: [1, 1, 0, 1, 0, 1, 1, 1, 0, 1, 0, 0],
                },
            ],
        },
    },
    {
        title: "Stats, nothing yet",
        note: "A search before anyone is sourced.",
        card: {
            ...keyed("stats", "search:fixture-draft"),
            scope: "search",
            search_id: "fixture-draft",
            title: "Data Engineer",
            status: "draft",
            since: null,
            funnel: {
                sourced: 0,
                qualified: 0,
                contacted: 0,
                replied: 0,
                interested: 0,
                handed_off: 0,
            },
            reply_rate: null,
            days: TREND_DATES,
            trend: Array<number>(12).fill(0),
            sent_trend: Array<number>(12).fill(0),
            today: { sent: 0, replies: 0, added: 0 },
            searches: [],
        },
    },
    {
        title: "Unknown type",
        note: "A card type the API can't build yet renders as a link.",
        card: {
            ...keyed("unavailable", "search:fixture-draft"),
            key: "timeline:search:fixture-draft",
            card_type: "timeline",
            reason: "unsupported",
            message: "This card can't be shown yet.",
        },
    },
];

const later = (minutes: number) => new Date(Date.now() + minutes * 60_000).toISOString();

function unknownIds(value: unknown): Set<unknown> {
    return new Set(Array.isArray(value) ? value : []);
}

/** What the fixture actions do to a card: enough to see each state. */
export function fakeAct(current: CardOut, verb: string, args: Record<string, unknown>): CardOut {
    switch (current.type) {
        case "plan":
            if (verb === "start") return { ...current, status: "running", can_start: false };
            if (verb === "edit_section") {
                const section = {
                    value: args.value,
                    by: "you" as const,
                    at: new Date().toISOString(),
                };
                return { ...current, brief: { ...current.brief, [String(args.section)]: section } };
            }
            if (verb === "set_rules") {
                const set = Object.fromEntries(Object.entries(args).filter(([, v]) => v !== null));
                return {
                    ...current,
                    rules: { ...current.rules, ...args },
                    effective: { ...current.effective, ...set },
                };
            }
            return current;
        case "file":
            return verb === "open" ? { ...current, text: JD } : current;
        case "people": {
            const ids = unknownIds(args.candidate_ids);
            if (verb === "approve" || verb === "skip") {
                const rows = current.rows.filter((r) => !ids.has(r.candidate_id));
                return {
                    ...current,
                    rows,
                    total: Math.max(0, current.total - (current.rows.length - rows.length)),
                };
            }
            if (verb === "undo") {
                const back = PEOPLE_ROWS.filter(
                    (r) =>
                        ids.has(r.candidate_id) &&
                        !current.rows.some((row) => row.candidate_id === r.candidate_id),
                );
                const rows = PEOPLE_ROWS.filter(
                    (r) =>
                        back.includes(r) ||
                        current.rows.some((row) => row.candidate_id === r.candidate_id),
                );
                return { ...current, rows, total: current.total + back.length };
            }
            return current;
        }
        case "person": {
            if (verb !== "approve" && verb !== "skip" && verb !== "undo") return current;
            const stage = verb === "approve" ? "approved" : verb === "skip" ? "skipped" : "new";
            return {
                ...current,
                stage,
                proposed: stage === "new" && current.fit !== null && current.fit >= current.line,
                can_approve: stage !== "approved",
                can_skip: stage !== "skipped",
                can_undo: stage !== "new",
            };
        }
        case "proposal":
            return {
                ...current,
                status: "resolved",
                accepted: verb === "accept",
                can_accept: false,
                can_dismiss: false,
            };
        case "resume":
            return {
                ...current,
                status: "resolved",
                resumed: verb === "resume",
                can_resume: false,
                can_dismiss: false,
            };
        case "draft":
            if (verb === "approve")
                return {
                    ...current,
                    status: "approved",
                    problem: "",
                    due_at: later(5),
                    can_approve: false,
                    can_cancel: true,
                };
            if (verb === "edit") {
                return {
                    ...current,
                    subject: typeof args.subject === "string" ? args.subject : current.subject,
                    body: typeof args.body === "string" ? args.body : current.body,
                };
            }
            if (verb === "discard") return { ...current, status: "cancelled" };
            if (verb === "cancel")
                return { ...current, status: "draft", can_cancel: false, can_approve: true };
            if (verb === "mark_sent")
                return { ...current, status: "sent", sent_at: new Date().toISOString() };
            return current;
        case "reply": {
            const answer = current.answer;
            if (verb === "send_answer" && answer)
                return {
                    ...current,
                    state: "answered",
                    answer: { ...answer, status: "approved", due_at: later(5) },
                };
            if (verb === "edit_answer" && answer) {
                return {
                    ...current,
                    answer: {
                        ...answer,
                        subject: typeof args.subject === "string" ? args.subject : answer.subject,
                        body: typeof args.body === "string" ? args.body : answer.body,
                    },
                };
            }
            if (verb === "take_over") return { ...current, state: "taken_over" };
            if (verb === "not_now") return { ...current, state: "not_now" };
            return current;
        }
        default:
            return current;
    }
}

/** The person card for a row of the people fixture. */
export function fixturePerson(id: string): CardOf<"person"> {
    const row = PEOPLE_ROWS.find((r) => r.candidate_id === id) ?? MAYA_ROW;
    return {
        ...MAYA,
        ...keyed("person", `candidate:${row.candidate_id}`),
        candidate_id: row.candidate_id,
        name: row.name,
        fit: row.fit,
        reason: row.reason,
        profile: {
            ...MAYA.profile,
            title: row.title,
            company: row.company,
            location: row.location,
            years: row.years,
        },
        reach: row.reach,
    };
}

function isCardOf<T extends CardType>(card: CardOut, type: T): card is CardOf<T> {
    return card.type === type;
}

/** The fixture with this title, checked to be a card of `type`. */
export function fixtureOf<T extends CardType>(title: string, type: T): CardOf<T> {
    const card = FIXTURES.find((f) => f.title === title)?.card;
    if (!card || !isCardOf(card, type)) throw new Error(`No ${type} fixture titled ${title}`);
    return card;
}

/** The fixture with this title, of whatever type it is. */
export function fixture(title: string): CardOut {
    const found = FIXTURES.find((f) => f.title === title);
    if (!found) throw new Error(title);
    return found.card;
}

/** Renders a card whose actions go through `fakeAct` (or a given actor) and re-render it. */
export function renderCard(
    initial: CardOut,
    actor?: (verb: string, args: Record<string, unknown>) => Promise<CardOut>,
) {
    let card = initial;
    const act = vi.fn(async (verb: string, args: Record<string, unknown> = {}) => {
        card = actor ? await actor(verb, args) : fakeAct(card, verb, args);
        view.rerender(createElement(CardView, { card, act }));
        return card;
    });
    const view = render(createElement(CardView, { card, act }));
    return { act };
}
