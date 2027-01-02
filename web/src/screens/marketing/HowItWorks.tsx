/* How it works: one search from the first message to a reply, each step with a small drawing of
   that moment in the app, then who Parley is for. The drawings follow one sample search (an ICU
   nurse) and are decorative; the text carries the meaning. */

import type { ReactNode } from "react";

import { Avatar } from "@/ui/Avatar";
import { Icon, type IconName } from "@/ui/Icon";
import { Mark } from "@/ui/Mark";

import { Gmail, LinkedIn, ParleyData, ProfilePdf, SalesNavigator } from "./SourceLogos";
import { PageHead, SiteLayout, StartBand } from "./SiteLayout";

const CARD =
    "rounded-[12px] border border-line bg-card shadow-[0_1px_2px_rgba(0,0,0,.04),0_10px_30px_-18px_rgba(0,0,0,.18)]";

function Stage({ children }: { children: ReactNode }) {
    return (
        <div
            aria-hidden="true"
            className="relative grid min-h-[300px] place-items-center overflow-hidden rounded-[24px] border border-line bg-side px-6 py-10 select-none sm:px-10"
        >
            <div className="pointer-events-none absolute inset-0 [background-image:radial-gradient(var(--line2)_1px,transparent_1px)] [background-size:18px_18px] [mask-image:radial-gradient(ellipse_75%_70%_at_50%_50%,black,transparent)]" />
            <div className="relative w-full max-w-[400px]">{children}</div>
        </div>
    );
}

function Who({ role }: { role: string }) {
    return (
        <div className="mb-1.5 flex items-center gap-1.5 text-[11.5px]">
            <Mark size={16} fg="var(--ink)" />
            <b className="font-semibold">Parley</b>
            <span className="text-mute">{role}</span>
        </div>
    );
}

function RoleArt() {
    return (
        <div className="flex flex-col gap-3">
            <div className="ml-auto max-w-[300px] rounded-[14px] bg-card px-3.5 py-2.5 text-[12.5px] leading-[1.5] shadow-[0_1px_2px_rgba(0,0,0,.05)]">
                I need an ICU nurse for nights in Calgary. Critical care experience, ACLS.
            </div>
            <div className={`${CARD} p-3.5`}>
                <Who role="Planner" />
                <p className="m-0 mb-2.5 font-prose text-[16px]">Registered Nurse, ICU</p>
                <div className="mb-3 flex flex-wrap gap-1.5">
                    {["Critical care, 3+ years", "ACLS", "Calgary, nights"].map((c) => (
                        <span
                            key={c}
                            className="rounded-[6px] border border-line2 px-2 py-0.5 text-[11px] text-mute"
                        >
                            {c}
                        </span>
                    ))}
                </div>
                <div className="flex items-center justify-end gap-1.5 border-t border-line pt-2.5">
                    <span className="mr-auto text-[11px] text-mute">Fit line 80</span>
                    <span className="rounded-md border border-line2 px-2 py-0.5 text-[11px]">
                        Edit
                    </span>
                    <span className="rounded-md bg-pri px-2 py-0.5 text-[11px] font-medium text-pri-ink">
                        Start search
                    </span>
                </div>
            </div>
        </div>
    );
}

function FindArt() {
    const sources: { name: string; logo: ReactNode }[] = [
        { name: "Our people data", logo: <ParleyData /> },
        { name: "Recruiter export", logo: <LinkedIn /> },
        { name: "Sales Navigator", logo: <SalesNavigator /> },
        { name: "Profile PDF", logo: <ProfilePdf /> },
    ];
    return (
        <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-5">
            <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
                {sources.map((s) => (
                    <li
                        key={s.name}
                        className={`${CARD} flex items-center gap-2 px-2.5 py-1.5 text-[11.5px]`}
                    >
                        <span className="size-4 flex-none">{s.logo}</span>
                        {s.name}
                    </li>
                ))}
            </ul>
            <div className="flex flex-col items-center gap-2">
                <span className="grid size-14 place-items-center rounded-[16px] bg-pri shadow-[0_8px_24px_-10px_rgba(0,0,0,.5)]">
                    <Mark size={30} fg="var(--pri-ink)" hl="var(--pri)" />
                </span>
                <span className="rounded-full border border-line2 bg-card px-2.5 py-0.5 font-mono text-[11px]">
                    +24 today
                </span>
            </div>
        </div>
    );
}

function ScoreArt() {
    const lines: { label: string; met: boolean }[] = [
        { label: "Critical care, 3+ years", met: true },
        { label: "ACLS certified", met: true },
        { label: "Night shifts", met: false },
    ];
    return (
        <div className={`${CARD} p-4`}>
            <div className="mb-3.5 flex items-center gap-2.5">
                <Avatar name="Amara Singh" />
                <div className="min-w-0 flex-1">
                    <b className="block text-[13px] font-medium">Amara Singh</b>
                    <small className="block text-[11.5px] text-mute">
                        ICU Nurse at Foothills · 6 yrs
                    </small>
                </div>
                <span className="flex items-center gap-1.5">
                    <span className="h-1 w-12 overflow-hidden rounded-sm bg-soft2">
                        <i className="block h-full w-[91%] bg-acc" />
                    </span>
                    <b className="font-mono text-[13px] font-medium">91</b>
                </span>
            </div>
            <ul className="m-0 flex list-none flex-col gap-2 border-t border-line p-0 pt-3">
                {lines.map((l) => (
                    <li key={l.label} className="flex items-center gap-2 text-[12px]">
                        <span
                            className={`grid size-4 place-items-center rounded-full ${l.met ? "bg-pri text-pri-ink" : "border border-line2 text-mute"}`}
                        >
                            <Icon name={l.met ? "check" : "clock"} size={10} stroke={2.4} />
                        </span>
                        {l.label}
                        <span className="ml-auto text-[11px] text-mute">
                            {l.met ? "Met" : "Partly"}
                        </span>
                    </li>
                ))}
            </ul>
        </div>
    );
}

function DraftArt() {
    return (
        <div className="flex flex-col gap-2.5">
            <div className={`${CARD} overflow-hidden`}>
                <div className="flex items-center gap-2 border-b border-hl-line bg-hl px-3 py-2 text-[11.5px]">
                    <span className="size-3.5">
                        <Gmail />
                    </span>
                    <b className="font-semibold">Intro email to Amara Singh</b>
                </div>
                <p className="m-0 px-3 py-2.5 font-prose text-[13px] leading-[1.5] text-mute">
                    Hi Amara, your six years in the Foothills ICU stood out…
                </p>
            </div>
            <div className={`${CARD} ml-8 overflow-hidden`}>
                <div className="flex items-center gap-2 border-b border-line px-3 py-2 text-[11.5px]">
                    <span className="size-3.5">
                        <LinkedIn />
                    </span>
                    <b className="font-semibold">LinkedIn InMail</b>
                    <span className="ml-auto text-[10.5px] text-mute">Day 3</span>
                </div>
                <div className="flex items-center justify-end gap-1.5 px-3 py-2">
                    <span className="rounded-md border border-line2 px-2 py-0.5 text-[11px]">
                        Copy message
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-md bg-pri px-2 py-0.5 text-[11px] font-medium text-pri-ink">
                        <Icon name="check" size={10} stroke={2.4} />I sent it
                    </span>
                </div>
            </div>
        </div>
    );
}

function ChecksArt() {
    const checks = [
        "You approved it",
        "Address verified",
        "Not contacted in the last 90 days",
        "Not on your never-contact list",
        "Under today's limit",
        "Outside quiet hours",
    ];
    return (
        <div className={`${CARD} p-4`}>
            <div className="mb-3 flex items-center gap-2 text-[12px]">
                <Icon name="shield" size={14} />
                <b className="font-semibold">Send checks</b>
                <span className="ml-auto rounded-full bg-soft px-2 py-0.5 text-[10.5px] text-mute">
                    6 of 6
                </span>
            </div>
            <ul className="m-0 grid list-none gap-1.5 p-0">
                {checks.map((c) => (
                    <li key={c} className="flex items-center gap-2 text-[12px] text-mute">
                        <span className="grid size-4 place-items-center rounded-full bg-[color-mix(in_srgb,var(--good)_14%,transparent)] text-good">
                            <Icon name="check" size={10} stroke={2.6} />
                        </span>
                        {c}
                    </li>
                ))}
            </ul>
        </div>
    );
}

function ReplyArt() {
    return (
        <div className="flex flex-col gap-2.5">
            <div className="flex items-end gap-2">
                <Avatar name="Amara Singh" />
                <div className={`${CARD} rounded-bl-[4px] px-3 py-2 text-[12.5px] leading-[1.45]`}>
                    Thanks for reaching out. Is the role permanent, and how long are the shifts?
                </div>
            </div>
            <div className="ml-[38px] flex flex-wrap items-center gap-1.5">
                <span className="rounded-full border border-line2 bg-card px-2 py-0.5 text-[11px]">
                    Question
                </span>
                <span className="rounded-full border border-line2 bg-card px-2 py-0.5 text-[11px] text-mute">
                    Follow-ups paused
                </span>
            </div>
            <div className={`${CARD} ml-[38px] p-3`}>
                <Who role="Writer" />
                <p className="m-0 font-prose text-[13px] leading-[1.5] text-mute">
                    It's a permanent full-time role with 12-hour night shifts…
                </p>
            </div>
        </div>
    );
}

function MorningArt() {
    const rows: { icon: IconName; label: string; n: number }[] = [
        { icon: "users", label: "People to review", n: 4 },
        { icon: "mail", label: "Drafts to approve", n: 2 },
        { icon: "message", label: "Replies to answer", n: 1 },
    ];
    return (
        <div className="flex flex-col items-center text-center">
            <span className="mb-1 text-[11px] text-faint">Monday, November 30</span>
            <p className="m-0 mb-4 font-prose text-[19px]">What should we work on, Avery?</p>
            <div className={`${CARD} w-full overflow-hidden text-left`}>
                <div className="flex items-center gap-2 border-b border-hl-line bg-hl px-3.5 py-2 text-[11.5px]">
                    <Icon name="inbox" size={13} />
                    <b className="font-semibold">Needs you</b>
                    <span className="text-mute">7 items</span>
                </div>
                {rows.map((r) => (
                    <div
                        key={r.label}
                        className="flex items-center gap-2.5 border-b border-line px-3.5 py-2 text-[12px] last:border-b-0"
                    >
                        <span className="text-mute">
                            <Icon name={r.icon} size={13} />
                        </span>
                        {r.label}
                        <span className="ml-auto font-mono text-[11.5px]">{r.n}</span>
                    </div>
                ))}
            </div>
        </div>
    );
}

interface Step {
    title: string;
    body: string;
    points: string[];
    Art: () => ReactNode;
}

const STEPS: Step[] = [
    {
        title: "Tell Parley about the role",
        body: "Describe who you're hiring in a few sentences, or paste or attach a job description. Parley replies with a plan.",
        points: [
            "Who to look for, where, and how each person will be scored",
            "Change anything in the chat or edit the plan directly",
            "Nothing runs until you start the search",
        ],
        Art: RoleArt,
    },
    {
        title: "Parley finds people",
        body: "Once the search is live, Parley looks for people every day and adds anyone you bring yourself.",
        points: [
            "Our people data, covering 850M+ people, included in your plan",
            "LinkedIn Recruiter, Sales Navigator and connections exports, profile PDFs and pasted profiles",
            "Duplicates skipped, and every person's source recorded",
        ],
        Art: FindArt,
    },
    {
        title: "Everyone is scored against your plan",
        body: "Each line of the rubric gets a verdict and the evidence behind it, so you can see why someone scored the way they did.",
        points: [
            "Job-related evidence only",
            "People above your fit line come to you; the rest stay out of the way",
            "Approve or skip one at a time or in a batch",
        ],
        Art: ScoreArt,
    },
    {
        title: "Parley drafts the outreach",
        body: "For each person you approve, Parley writes an intro grounded in their profile, with follow-ups to match.",
        points: [
            "Email from your Gmail, after the address is found and checked",
            "LinkedIn connection notes and InMails for you to send yourself",
            "You approve, edit or discard every draft",
        ],
        Art: DraftArt,
    },
    {
        title: "Checks run before anything sends",
        body: "Every email and LinkedIn message passes the same checks first. If one fails, the message waits and says why.",
        points: [],
        Art: ChecksArt,
    },
    {
        title: "Replies come back to the conversation",
        body: "Parley reads replies in Gmail, along with bounces, opt-outs and any replies you paste in from LinkedIn, and stops follow-ups as soon as someone answers.",
        points: [
            "Each reply sorted: interested, a question, not now, a decline or an opt-out",
            "Answers drafted for you to check before they go",
            "Questions about pay, or anything in your hand-off rules, come straight to you",
        ],
        Art: ReplyArt,
    },
    {
        title: "Every morning, one place to start",
        body: "Today opens with a short brief of what happened overnight and everything that needs you across your searches.",
        points: [],
        Art: MorningArt,
    },
];

const AUDIENCES: { icon: IconName; title: string; body: string }[] = [
    {
        icon: "users",
        title: "Recruiters",
        body: "Run several open roles at once, each in its own conversation. Parley keeps sourcing and following up between your check-ins.",
    },
    {
        icon: "user",
        title: "Hiring managers",
        body: "Hire without a sourcing team. Describe the person you need, approve who looks right and reach them from your own email and LinkedIn.",
    },
];

export function HowItWorks() {
    return (
        <SiteLayout title="How it works" path="/how-it-works">
            <PageHead
                eyebrow="How it works"
                title="From the first message to the first reply"
                lede="Each role is one conversation. Parley searches, scores and drafts, and asks you before anything is sent."
            />

            <section className="mx-auto max-w-[1120px] px-4 pb-20 sm:px-6 md:pb-28">
                <ol className="m-0 flex list-none flex-col gap-16 p-0 md:gap-24">
                    {STEPS.map((s, i) => (
                        <li
                            key={s.title}
                            className="grid items-center gap-8 md:grid-cols-2 md:gap-14 lg:gap-20"
                        >
                            <div className={i % 2 ? "md:order-2" : ""}>
                                <span className="mb-4 inline-flex items-center gap-2 font-mono text-[12px] text-mute">
                                    <span className="grid size-6 place-items-center rounded-full border border-line2 bg-card text-[11px] text-ink">
                                        {i + 1}
                                    </span>
                                    Step {i + 1} of {STEPS.length}
                                </span>
                                <h2 className="m-0 mb-3 font-prose text-[28px] leading-[1.15] font-normal tracking-[-0.015em] sm:text-[34px]">
                                    {s.title}
                                </h2>
                                <p className="m-0 text-[16px] leading-[1.65] text-mute">{s.body}</p>
                                {s.points.length ? (
                                    <ul className="m-0 mt-5 flex list-none flex-col gap-2.5 p-0">
                                        {s.points.map((p) => (
                                            <li
                                                key={p}
                                                className="flex gap-2.5 text-[15px] leading-[1.55]"
                                            >
                                                <span className="mt-[3px] flex-none text-mute">
                                                    <Icon name="check" size={14} stroke={2.2} />
                                                </span>
                                                {p}
                                            </li>
                                        ))}
                                    </ul>
                                ) : null}
                            </div>
                            <div className={i % 2 ? "md:order-1" : ""}>
                                <Stage>
                                    <s.Art />
                                </Stage>
                            </div>
                        </li>
                    ))}
                </ol>
                <p className="mt-14 mb-0 text-center text-[13px] text-faint">
                    People shown are samples.
                </p>
            </section>

            <section className="border-t border-line">
                <div className="mx-auto max-w-[1120px] px-4 py-20 sm:px-6 md:py-28">
                    <h2 className="m-0 mb-12 text-center font-prose text-[34px] leading-[1.1] font-normal tracking-[-0.02em] sm:text-[46px]">
                        Who it's for
                    </h2>
                    <div className="grid gap-4 md:grid-cols-2">
                        {AUDIENCES.map((a) => (
                            <div
                                key={a.title}
                                className="rounded-[20px] border border-line bg-card p-7 sm:p-9"
                            >
                                <span className="mb-6 grid size-11 place-items-center rounded-[12px] border border-line bg-side">
                                    <Icon name={a.icon} size={19} />
                                </span>
                                <h3 className="m-0 mb-2 text-[18px] font-semibold">{a.title}</h3>
                                <p className="m-0 text-[15.5px] leading-[1.65] text-mute">
                                    {a.body}
                                </p>
                            </div>
                        ))}
                    </div>
                    <p className="mt-8 mb-0 text-center text-[14.5px] text-mute">
                        Available in Canada and the US. Email goes from Gmail and Google Workspace
                        accounts, and you send LinkedIn notes and InMails from your own account.
                    </p>
                </div>
            </section>

            <StartBand />
        </SiteLayout>
    );
}
