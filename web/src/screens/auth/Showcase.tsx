/* The sign-in panel's showcase: a slow deck of moments from different searches (a shortlist, drafts
   waiting for approval, a reply handed over, the morning brief). Every few seconds the front card
   lifts away and the next rises from the stack. It pauses while the pointer is over it, and under
   reduced motion it shows the first moment only. Decorative, with sample people. */

import { useEffect, useRef, useState, type ReactNode } from "react";

import { Avatar } from "@/ui/Avatar";
import { FitScore } from "@/ui/FitScore";
import { Icon, type IconName } from "@/ui/Icon";
import { Mark } from "@/ui/Mark";
import { prefersReducedMotion } from "@/ui/theme";

import "./showcase.css";

const STEP_MS = 5200;

function Who({ role, time }: { role: string; time: string }) {
    return (
        <div className="mb-2 flex items-center gap-2 text-[12.5px]">
            <Mark size={18} fg="var(--ink)" />
            <b className="font-semibold">Parley</b>
            <span className="text-faint">{role}</span>
            <span className="ml-auto font-mono text-[11.5px] text-faint">{time}</span>
        </div>
    );
}

function Search({ icon, title }: { icon: IconName; title: string }) {
    return (
        <span className="mb-3 inline-flex items-center gap-1.5 rounded-full border border-line bg-card px-2.5 py-1 text-[12px] text-mute">
            <Icon name={icon} size={13} />
            {title}
        </span>
    );
}

function Shortlist() {
    const people = [
        { name: "Amara Singh", role: "ICU Nurse at Foothills · 6 yrs", fit: 91 },
        { name: "Jonah Reid", role: "Critical Care RN · Edmonton", fit: 88 },
        { name: "Lucia Ortiz", role: "ICU Charge Nurse · Calgary", fit: 84 },
    ];
    return (
        <>
            <Who role="Sourcer" time="7:02" />
            <p className="m-0 mb-3 font-prose text-[15.5px] leading-[1.5]">
                I found 24 people overnight. These three clear your bar.
            </p>
            <div className="overflow-hidden rounded-[10px] border border-line">
                {people.map((p, i) => (
                    <div
                        key={p.name}
                        className={`sc-row grid grid-cols-[30px_minmax(0,1fr)_auto] items-center gap-3 px-3 py-2.5 ${i ? "border-t border-line" : ""}`}
                        style={{ animationDelay: `${String(0.25 + i * 0.12)}s` }}
                    >
                        <Avatar name={p.name} />
                        <div className="min-w-0">
                            <b className="block text-[13px] font-medium">{p.name}</b>
                            <small className="block truncate text-[12px] text-mute">{p.role}</small>
                        </div>
                        <FitScore score={p.fit} />
                    </div>
                ))}
            </div>
        </>
    );
}

function Drafts() {
    return (
        <>
            <Who role="Writer" time="9:14" />
            <p className="m-0 mb-3 font-prose text-[15.5px] leading-[1.5]">
                Marcus closed a regional expansion last year. Here's an intro and a LinkedIn
                follow-up.
            </p>
            <div className="flex flex-col gap-2">
                <div
                    className="sc-row overflow-hidden rounded-[10px] border border-hl-line"
                    style={{ animationDelay: "0.25s" }}
                >
                    <div className="flex items-center gap-2 border-b border-hl-line bg-hl px-3 py-2 text-[12px]">
                        <Icon name="mail" size={13} />
                        <b className="font-semibold">Intro email to Marcus Hale</b>
                        <span className="ml-auto text-[11px] text-mute">Day 0</span>
                    </div>
                    <p className="m-0 truncate px-3 py-2 font-prose text-[13px] text-mute">
                        Hi Marcus, the way you grew the West region at Brightline stood out…
                    </p>
                </div>
                <div
                    className="sc-row flex items-center gap-2 rounded-[10px] border border-line px-3 py-2 text-[12px]"
                    style={{ animationDelay: "0.37s" }}
                >
                    <Icon name="linkedin" size={13} />
                    <b className="font-semibold">LinkedIn message</b>
                    <span className="text-mute">Day 3</span>
                    <span className="ml-auto inline-flex items-center gap-1 rounded-md bg-pri px-2 py-0.5 text-[11px] font-medium text-pri-ink">
                        <Icon name="check" size={11} stroke={2.4} />
                        Approve
                    </span>
                </div>
            </div>
        </>
    );
}

function Handoff() {
    return (
        <>
            <Who role="Writer" time="11:40" />
            <div className="sc-row mb-3 flex items-end gap-2" style={{ animationDelay: "0.15s" }}>
                <Avatar name="Diego Alvarez" />
                <div className="rounded-[12px] rounded-bl-[4px] border border-line bg-card px-3 py-2 text-[13px] leading-[1.45]">
                    Sounds good. Is it a union shop, and what's the hourly rate?
                </div>
            </div>
            <div
                className="sc-row flex flex-wrap items-center gap-1.5 pl-9"
                style={{ animationDelay: "0.35s" }}
            >
                <span className="rounded-full border border-line2 bg-card px-2 py-0.5 text-[11.5px]">
                    Question
                </span>
                <span className="inline-flex items-center gap-1 rounded-full border border-hl-line bg-hl px-2 py-0.5 text-[11.5px] text-hl-ink">
                    <Icon name="handoff" size={12} />
                    Asks about pay, handed to you
                </span>
            </div>
            <p
                className="sc-row m-0 mt-3 pl-9 text-[12.5px] text-mute"
                style={{ animationDelay: "0.5s" }}
            >
                Parley stopped the follow-ups to Diego. The answer waits for you.
            </p>
        </>
    );
}

function Brief() {
    const rows: { icon: IconName; label: string; n: number }[] = [
        { icon: "users", label: "People to review", n: 6 },
        { icon: "mail", label: "Drafts to approve", n: 2 },
        { icon: "message", label: "Replies to answer", n: 1 },
    ];
    return (
        <>
            <Who role="Morning brief" time="7:30" />
            <p className="m-0 mb-3 font-prose text-[15.5px] leading-[1.5]">
                Good morning. Three searches moved overnight, and nine things are waiting on you.
            </p>
            <div className="overflow-hidden rounded-[10px] border border-line">
                {rows.map((r, i) => (
                    <div
                        key={r.label}
                        className={`sc-row flex items-center gap-2.5 px-3 py-2.5 text-[13px] ${i ? "border-t border-line" : ""}`}
                        style={{ animationDelay: `${String(0.25 + i * 0.12)}s` }}
                    >
                        <span className="text-mute">
                            <Icon name={r.icon} size={14} />
                        </span>
                        {r.label}
                        <span className="ml-auto font-mono text-[12.5px]">{r.n}</span>
                    </div>
                ))}
            </div>
        </>
    );
}

const MOMENTS: { search: { icon: IconName; title: string }; Body: () => ReactNode }[] = [
    { search: { icon: "users", title: "Registered Nurse, ICU · Calgary" }, Body: Shortlist },
    { search: { icon: "chart", title: "Enterprise Account Executive · Remote" }, Body: Drafts },
    { search: { icon: "settings", title: "Licensed Electrician · Toronto" }, Body: Handoff },
    { search: { icon: "home", title: "Today" }, Body: Brief },
];

export function Showcase() {
    const [reduced] = useState(prefersReducedMotion);
    const [at, setAt] = useState(0);
    const [paused, setPaused] = useState(false);
    // How long the front card has been shown, so a pause resumes where the progress bar stopped.
    const shown = useRef({ at: 0, ms: 0 });

    useEffect(() => {
        if (reduced || paused) return;
        if (shown.current.at !== at) shown.current = { at, ms: 0 };
        const started = Date.now();
        const timer = window.setTimeout(() => {
            setAt((i) => (i + 1) % MOMENTS.length);
        }, STEP_MS - shown.current.ms);
        return () => {
            window.clearTimeout(timer);
            shown.current.ms += Date.now() - started;
        };
    }, [at, paused, reduced]);

    return (
        <div
            aria-hidden="true"
            className={`select-none ${paused ? "sc-paused" : ""}`}
            onMouseEnter={() => {
                setPaused(true);
            }}
            onMouseLeave={() => {
                setPaused(false);
            }}
        >
            <div className="sc-deck relative h-[372px]">
                {MOMENTS.map((m, i) => {
                    const depth = (i - at + MOMENTS.length) % MOMENTS.length;
                    const state =
                        depth === 0
                            ? "front"
                            : depth === MOMENTS.length - 1
                              ? "gone"
                              : `back${String(depth)}`;
                    return (
                        <div key={m.search.title} className={`sc-card sc-${state}`}>
                            <div className="sc-chip">
                                <Search {...m.search} />
                            </div>
                            <div className="sc-shell h-[272px] overflow-hidden rounded-[14px] border border-line bg-card p-4 shadow-[var(--pop)]">
                                <div className="sc-body">
                                    {depth === 0 ? <m.Body key={at} /> : <m.Body />}
                                </div>
                            </div>
                        </div>
                    );
                })}
            </div>
            <div className="mt-5 flex gap-1.5">
                {MOMENTS.map((m, i) => (
                    <span
                        key={m.search.title}
                        className="h-[3px] flex-1 overflow-hidden rounded-full bg-line2"
                    >
                        <i
                            key={i === at ? `on-${String(at)}` : "off"}
                            className={`block h-full rounded-full bg-ink ${i < at ? "w-full" : i === at && !reduced ? "sc-fill" : "w-0"}`}
                            style={{ animationDuration: `${String(STEP_MS)}ms` }}
                        />
                    </span>
                ))}
            </div>
        </div>
    );
}
