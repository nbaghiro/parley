/* The marketing page's product demo: a recruiter describes a role in the chat, Parley proposes a
   plan, scores people and drafts an intro that waits for approval. It's built from the same
   layout as the app (sidebar, title bar, thread, composer) and loops like a muted video with a
   pause button. Sample people only. */

import { useEffect, useRef, useState } from "react";

import { Av, I, PlayPause, Tile, Who } from "@/screens/videos/kit";

import "./demo.css";

const PEOPLE = [
    {
        initials: "MO",
        name: "Maya Okafor",
        role: "Staff Engineer at Northwind Pay · 9 yrs · Toronto",
        fit: 92,
        hue: 42,
    },
    {
        initials: "DR",
        name: "Daniel Reyes",
        role: "Senior Backend Engineer at Brightledger · 7 yrs · Remote",
        fit: 87,
        hue: 16,
    },
    {
        initials: "PN",
        name: "Priya Natarajan",
        role: "Backend Lead at Fernpay · 8 yrs · Vancouver",
        fit: 81,
        hue: 232,
    },
];

const RUBRIC = [
    { label: "Payments or ledger experience", w: 35 },
    { label: "Go or Java in production", w: 25 },
    { label: "Seniority and scope", w: 25 },
];

/* The pointer that moves onto a control and clicks it, so every action in the demo is seen
   being taken. Each one is timed by its own class in demo.css. */
function Cursor({ at }: { at: string }) {
    return (
        <span className={`pd-cursor pd-cur-${at}`}>
            <svg viewBox="0 0 24 24">
                <path d="M5 3l13 7.5-5.6 1.6L15.6 19l-2.6 1.3-3.2-6.9L5 17.2z" />
            </svg>
        </span>
    );
}

export function ProductDemo() {
    const [paused, setPaused] = useState(false);
    // The loop waits until the demo is on screen, so visitors always see it start with the
    // description being typed rather than joining partway through.
    const [seen, setSeen] = useState(false);
    const wrap = useRef<HTMLDivElement>(null);
    useEffect(() => {
        const el = wrap.current;
        if (!el || typeof IntersectionObserver === "undefined") {
            setSeen(true);
            return;
        }
        const observer = new IntersectionObserver(
            (entries) => {
                if (entries.some((e) => e.isIntersecting)) {
                    setSeen(true);
                    observer.disconnect();
                }
            },
            { threshold: 0.35 },
        );
        observer.observe(el);
        return () => {
            observer.disconnect();
        };
    }, []);

    const screen = (
        <div className="relative">
            <div
                className="pd"
                role="img"
                aria-label="Product demo: a recruiter describes a role, Parley proposes a search plan, scores three candidates and drafts an intro email that waits for approval."
            >
                <div className="pd-side" aria-hidden="true">
                    <div className="pd-brand">
                        <Tile />
                        <span>Parley</span>
                        <span className="pd-brand-x">
                            <I name="sidebar" />
                        </span>
                    </div>
                    <div className="pd-new">
                        <I name="plus" />
                        <span>New search</span>
                        <span className="pd-kbd">N</span>
                    </div>
                    <div className="pd-nav pd-today">
                        <I name="home" />
                        <span>Today</span>
                    </div>
                    <div className="pd-nav">
                        <I name="inbox" />
                        <span>Needs you</span>
                        <span className="pd-count pd-needs-n">
                            <span className="pd-swap">
                                <span className="pd-n0">1</span>
                                <span className="pd-n1">2</span>
                                <span className="pd-n2">1</span>
                            </span>
                        </span>
                    </div>
                    <div className="pd-label">Searches</div>
                    <div className="pd-nav on pd-first">
                        <span className="pd-sdot pd-sdot-live" />
                        <span className="pd-ell">Senior Backend Engineer, Payments</span>
                    </div>
                    <div className="pd-nav">
                        <span className="pd-sdot pd-sdot-on" />
                        <span className="pd-ell">Account Executive, Mid-Market</span>
                        <span className="pd-count">1</span>
                    </div>
                    <div className="pd-nav">
                        <span className="pd-sdot" />
                        <span className="pd-ell">Clinic Operations Manager</span>
                    </div>
                    <div className="pd-side-foot">
                        <div className="pd-nav">
                            <I name="shield" />
                            <span>Ground rules</span>
                        </div>
                        <div className="pd-nav">
                            <I name="settings" />
                            <span>Settings</span>
                        </div>
                        <div className="pd-me-row">
                            <Av initials="AC" hue={330} />
                            <span className="pd-me-t">
                                <b>Avery Chen</b>
                                <small>avery@northwind.example</small>
                            </span>
                            <I name="logout" />
                        </div>
                    </div>
                </div>

                <div className="pd-main" aria-hidden="true">
                    <div className="pd-top">
                        <span className="pd-new-t">
                            <b>Today</b>
                            <span className="pd-sep">·</span>
                            Morning brief
                        </span>
                        <b className="pd-title-t">Senior Backend Engineer, Payments</b>
                        <span className="pd-sep pd-title-t">·</span>
                        <span className="pd-swap pd-status-t pd-title-t">
                            <span className="pd-s0">Draft</span>
                            <span className="pd-s1">Live</span>
                        </span>
                        <span className="pd-needpill">1 needs you</span>
                        <I name="chevronDown" />
                        <span className="pd-top-r">
                            <span className="pd-swap">
                                <span className="pd-s0" />
                                <span className="pd-s1 pd-pause">
                                    <I name="pause" />
                                    Pause
                                </span>
                            </span>
                        </span>
                    </div>

                    <div className="pd-home">
                        <div className="pd-home-head">
                            <span className="pd-home-date">Monday, November 30</span>
                            <span className="pd-home-q">What should we work on, Avery?</span>
                            <span className="pd-home-sum">
                                Overnight Parley found 6 new people for Account Executive,
                                Mid-Market. One reply is waiting on you.
                            </span>
                        </div>
                        <div className="pd-home-needs">
                            <div className="pd-home-needs-h">
                                <I name="inbox" />
                                <b>Needs you</b>
                                <span>1 item</span>
                            </div>
                            <div className="pd-home-row">
                                <Av initials="HL" hue={210} />
                                <span className="pd-home-row-t">
                                    <b>Hannah Lee replied</b>
                                    <small>
                                        Asks about the salary range · Account Executive, Mid-Market
                                    </small>
                                </span>
                                <span className="pd-home-open">
                                    Open
                                    <I name="chevronRight" />
                                </span>
                            </div>
                        </div>
                    </div>

                    <div className="pd-thread">
                        <div className="pd-col">
                            <div className="pd-item pd-u">
                                <div className="pd-in pd-me">
                                    <div className="pd-day">Today</div>
                                    <div className="pd-bubble">
                                        I'm hiring a senior backend engineer for our payments team.
                                        Toronto or remote in Canada, six or more years, ideally
                                        someone who has worked on ledgers.
                                    </div>
                                    <span className="pd-meta pd-mono">Avery · 9:41 AM</span>
                                </div>
                            </div>

                            <div className="pd-item pd-st1">
                                <div className="pd-in pd-status">
                                    <span className="pd-dot" />
                                    Working out the search
                                </div>
                            </div>

                            <div className="pd-item pd-p1">
                                <div className="pd-in">
                                    <Who role="Planner" time="9:41 AM" />
                                    <p className="pd-prose">
                                        Here's the plan. Change anything before I start.
                                    </p>
                                    <div className="pd-card">
                                        <div className="pd-plan-h">
                                            <span className="pd-plan-t">
                                                Senior Backend Engineer, Payments
                                            </span>
                                            <small>
                                                Northwind · Toronto or remote in Canada · Draft
                                            </small>
                                        </div>
                                        <div className="pd-sec">
                                            <span className="pd-sec-k">
                                                <b>Who to look for</b>
                                                <small>
                                                    <I name="sparkle" />
                                                    Parley
                                                </small>
                                            </span>
                                            <span className="pd-chips">
                                                <span className="pd-chip">
                                                    Payments or ledger systems
                                                </span>
                                                <span className="pd-chip">Go or Java</span>
                                                <span className="pd-chip">6+ years backend</span>
                                            </span>
                                        </div>
                                        <div className="pd-sec">
                                            <span className="pd-sec-k">
                                                <b>How I'll score</b>
                                                <small>
                                                    <I name="sparkle" />
                                                    Parley
                                                </small>
                                            </span>
                                            <span className="pd-rubric">
                                                {RUBRIC.map((r) => (
                                                    <span key={r.label} className="pd-rb">
                                                        <span className="pd-ell">{r.label}</span>
                                                        <span className="pd-bar">
                                                            <i
                                                                style={{
                                                                    width: `${String(r.w * 2.4)}%`,
                                                                }}
                                                            />
                                                        </span>
                                                        <span className="pd-mono">{r.w}%</span>
                                                    </span>
                                                ))}
                                            </span>
                                        </div>
                                        <div className="pd-foot">
                                            <span className="pd-foot-note">
                                                Fit line 80. You approve every message.
                                            </span>
                                            <span className="pd-btn pd-dim-a">
                                                <I name="edit" />
                                                Edit
                                            </span>
                                            <span className="pd-press">
                                                <span className="pd-swap">
                                                    <span className="pd-btn p pd-press-a pd-pa0">
                                                        Start search
                                                    </span>
                                                    <span className="pd-btn done pd-pa1">
                                                        <I name="check" />
                                                        Search started
                                                    </span>
                                                </span>
                                                <Cursor at="a" />
                                            </span>
                                        </div>
                                    </div>
                                </div>
                            </div>

                            <div className="pd-item pd-st2">
                                <div className="pd-in pd-status">
                                    <span className="pd-dot" />
                                    Searching our people data and scoring each profile
                                </div>
                            </div>

                            <div className="pd-item pd-p2">
                                <div className="pd-in">
                                    <Who role="Sourcer" time="9:58 AM" />
                                    <p className="pd-prose">
                                        I scored 38 people. These three clear your bar.
                                    </p>
                                    <div className="pd-card pd-hlcard">
                                        <div className="pd-hl-h">
                                            <I name="users" />
                                            <b>3 people to approve</b>
                                            <span>Senior Backend Engineer, Payments</span>
                                        </div>
                                        {PEOPLE.map((p, i) => (
                                            <div
                                                key={p.name}
                                                className={`pd-person pd-r${String(i + 1)}`}
                                            >
                                                <span className="pd-press">
                                                    <span className={`pd-cb pd-cb${String(i + 1)}`}>
                                                        <I name="check" />
                                                    </span>
                                                    {i < 2 ? (
                                                        <Cursor at={`cb${String(i + 1)}`} />
                                                    ) : null}
                                                </span>
                                                <Av initials={p.initials} hue={p.hue} />
                                                <span className="pd-person-t">
                                                    <b>{p.name}</b>
                                                    <small className="pd-ell">{p.role}</small>
                                                </span>
                                                <span className="pd-fit">
                                                    <span className="pd-bar">
                                                        <i style={{ width: `${String(p.fit)}%` }} />
                                                    </span>
                                                    <b className="pd-mono">{p.fit}</b>
                                                </span>
                                            </div>
                                        ))}
                                        <div className="pd-foot">
                                            <span className="pd-foot-note pd-swap">
                                                <span className="pd-c0">0 selected</span>
                                                <span className="pd-c1">2 selected</span>
                                            </span>
                                            <span className="pd-btn ghost pd-dim-b">
                                                Skip selected
                                            </span>
                                            <span className="pd-press">
                                                <span className="pd-swap">
                                                    <span className="pd-btn p pd-press-b pd-pb0">
                                                        <I name="check" />
                                                        Approve selected
                                                    </span>
                                                    <span className="pd-btn done pd-pb1">
                                                        <I name="check" />2 approved
                                                    </span>
                                                </span>
                                                <Cursor at="b" />
                                            </span>
                                        </div>
                                    </div>
                                </div>
                            </div>

                            <div className="pd-item pd-p3">
                                <div className="pd-in">
                                    <Who role="Writer" time="10:02 AM" />
                                    <p className="pd-prose">
                                        Here's an intro for Maya. It goes from your Gmail once you
                                        approve it.
                                    </p>
                                    <div className="pd-card pd-hlcard">
                                        <div className="pd-hl-h">
                                            <I name="mail" />
                                            <b>Intro email to Maya Okafor</b>
                                            <span>from avery@northwind.example</span>
                                            <span className="pd-fitchip">92 fit</span>
                                        </div>
                                        <div className="pd-mail">
                                            <small>
                                                To maya.okafor@northwindpay.example, verified
                                            </small>
                                            <b>Senior Backend Engineer, Payments at Northwind</b>
                                            <p>
                                                Hi Maya, your work on the ledger migration at
                                                Northwind Pay is close to what our payments team is
                                                building next. Would you be open to a short call
                                                next week?
                                            </p>
                                        </div>
                                        <div className="pd-foot">
                                            <span className="pd-foot-note pd-swap">
                                                <span className="pd-m0">
                                                    Nothing sends until you approve it.
                                                </span>
                                                <span className="pd-m1 pd-sent">
                                                    <I name="check" />
                                                    Sent from your Gmail at 10:04 AM
                                                </span>
                                            </span>
                                            <span className="pd-btn ghost pd-act">Discard</span>
                                            <span className="pd-btn pd-act">
                                                <I name="edit" />
                                                Edit
                                            </span>
                                            <span className="pd-act">
                                                <span className="pd-press">
                                                    <span className="pd-btn p pd-press-c">
                                                        <I name="check" />
                                                        Approve and send
                                                    </span>
                                                    <Cursor at="c" />
                                                </span>
                                            </span>
                                        </div>
                                    </div>
                                </div>
                            </div>
                        </div>
                    </div>

                    <div className="pd-bottom">
                        <div className="pd-sugg">
                            <span>Show me the proposed people</span>
                            <span>Lower the fit line to 75</span>
                            <span>What are the must-haves?</span>
                        </div>
                        <div className="pd-comp">
                            <span className="pd-comp-line">
                                <span className="pd-comp-ph">
                                    Ask Parley, or paste a LinkedIn profile to add someone
                                </span>
                                <span className="pd-typed">
                                    I'm hiring a senior backend engineer for our payments team.
                                    Toronto or remote in Canada…
                                </span>
                            </span>
                            <span className="pd-comp-row">
                                <I name="plus" />
                                <span className="pd-comp-rule">
                                    <span className="pd-gdot" />
                                    You approve every message before it sends
                                </span>
                                <span className="pd-send pd-send-arm">
                                    <I name="arrowUp" />
                                </span>
                            </span>
                        </div>
                    </div>
                </div>
            </div>
            <PlayPause
                paused={paused}
                what="demo"
                onToggle={() => {
                    setPaused((p) => !p);
                }}
            />
        </div>
    );

    return (
        <div ref={wrap} className={paused || !seen ? "pd-wrap pd-paused" : "pd-wrap"}>
            <div className="pd-window">{screen}</div>
        </div>
    );
}
