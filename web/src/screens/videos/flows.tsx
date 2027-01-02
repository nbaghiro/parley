/* Five product videos, each a short loop of one flow in the app. Times are in ms from the start of
   the loop; `at(ms)` is true from that moment on. Sample people and companies only. */

import { during, typed, useClock } from "./clock";
import { Av, Btn, Frame, I, Me, Parley, Reveal, Screen, Status, type SideSearch } from "./kit";

const BASE_SEARCHES: SideSearch[] = [
    { title: "Senior Backend Engineer, Payments", state: "live" },
    { title: "Account Executive, Mid-Market", state: "live", count: 1 },
    { title: "Staff Product Designer", state: "live" },
];

const ROLE =
    "Find me a senior product designer in Vancouver, hybrid, who has shipped a design system.";
const TWEAK = "Make it remote anywhere in BC too.";

export function NewSearchVideo() {
    const D = 19000;
    const clock = useClock(D);
    const t = clock.t;
    const at = (ms: number) => t >= ms;
    const docked = at(4000);
    const live = at(14200);

    const text =
        t < 3950
            ? typed(ROLE, t, 900, 3600)
            : during(t, 8600, 10400)
              ? typed(TWEAK, t, 8600, 10100)
              : "";

    return (
        <Screen clock={clock}>
            <Frame
                label="A recruiter describes a new role on Today. Parley opens a new search, drafts a plan, takes a change in chat and starts searching."
                t={t}
                duration={D}
                nav={docked ? "search" : "today"}
                activeSearch="Senior Product Designer"
                needs={3}
                searches={[
                    {
                        title: "Senior Product Designer",
                        state: live ? "live" : "draft",
                        show: docked,
                    },
                    ...BASE_SEARCHES.slice(0, 2),
                ]}
                top={
                    docked ? (
                        <>
                            <b>Senior Product Designer</b>
                            <span className="pd-sep">·</span>
                            <span className="vd-swap">
                                <span className={live ? "off" : ""}>Draft</span>
                                <span className={live ? "" : "off"}>Live</span>
                            </span>
                            <I name="chevronDown" />
                        </>
                    ) : (
                        <>
                            <b>Today</b>
                            <span className="pd-sep">·</span>
                            <span className="text-mute">Monday, December 1</span>
                        </>
                    )
                }
                composer={{
                    text,
                    placeholder: docked
                        ? "Reply to adjust the plan"
                        : "Describe a role, ask about a search, or give an instruction",
                    pressed: during(t, 3750, 3950) || during(t, 10250, 10450),
                    centered: !docked,
                    chips: [
                        "Make it remote anywhere in BC too",
                        "Raise the fit line to 85",
                        "Add a LinkedIn note on day 3",
                    ],
                    above: (
                        <>
                            <div className="vd-hello">What should we work on, Avery?</div>
                            <p className="vd-sum">
                                Two replies came in overnight and one intro is waiting for you.
                            </p>
                        </>
                    ),
                    below: (
                        <div className="vd-needs">
                            <div className="vd-needs-h">
                                <I name="inbox" />
                                <b>Needs you</b> · 3 items
                            </div>
                            <div className="vd-needs-row">
                                <span className="vd-n">2</span>
                                <span>
                                    replies to answer <small>· Account Executive, Mid-Market</small>
                                </span>
                                <span className="vd-open">Open</span>
                            </div>
                        </div>
                    ),
                }}
            >
                <Reveal on={at(4300)}>
                    <Me time="9:41 AM" day="Today">
                        {ROLE}
                    </Me>
                </Reveal>
                <Reveal on={during(t, 4800, 6200)}>
                    <Status>Reading the role</Status>
                </Reveal>
                <Reveal on={at(6200)}>
                    <Parley role="Planner" time="9:41 AM">
                        <p className="pd-prose">Here's the plan. Change anything before I start.</p>
                        <div className="pd-card">
                            <div className="pd-plan-h">
                                <span className="pd-plan-t">Senior Product Designer</span>
                                <small>Northwind · Vancouver, hybrid · Draft</small>
                            </div>
                            <div className="vd-rows">
                                <div className="vd-row">
                                    <b>Must have</b>
                                    <span>Shipped a design system, 6+ years in product design</span>
                                </div>
                                <div className={at(12000) ? "vd-row changed" : "vd-row"}>
                                    <b>Where</b>
                                    <span>
                                        {at(12000) ? (
                                            <>
                                                <span className="vd-from">Vancouver, hybrid</span>
                                                <span className="vd-to">
                                                    Vancouver hybrid, or remote in BC
                                                </span>
                                            </>
                                        ) : (
                                            "Vancouver, hybrid"
                                        )}
                                    </span>
                                </div>
                                <div className="vd-row">
                                    <b>Fit line</b>
                                    <span>
                                        80, scored on systems work, B2B product and seniority
                                    </span>
                                </div>
                            </div>
                            <div className="pd-foot">
                                <span className="pd-foot-note">
                                    {live ? "Searching now" : "You approve every message."}
                                </span>
                                <Btn icon="edit">Edit</Btn>
                                <Btn primary pressed={during(t, 13700, 13950)}>
                                    Start search
                                </Btn>
                            </div>
                        </div>
                    </Parley>
                </Reveal>
                <Reveal on={at(10600)}>
                    <Me time="9:43 AM">{TWEAK}</Me>
                </Reveal>
                <Reveal on={at(11300)}>
                    <Parley role="Planner" time="9:43 AM">
                        <p className="pd-prose">
                            Done. I've widened where to look and left the rest of the plan as it
                            was.
                        </p>
                    </Parley>
                </Reveal>
                <Reveal on={during(t, 14200, 16000)}>
                    <Status>Searching our people data</Status>
                </Reveal>
                <Reveal on={at(16000)}>
                    <Parley role="Sourcer" time="9:44 AM">
                        <p className="pd-prose">
                            I found 31 people and I'm scoring them against the plan now.
                        </p>
                    </Parley>
                </Reveal>
            </Frame>
        </Screen>
    );
}

const ASK =
    "Shorter, please. Base is 120 to 140k plus commission, and it's remote anywhere in Canada.";

export function ReplyVideo() {
    const D = 19000;
    const clock = useClock(D);
    const t = clock.t;
    const at = (ms: number) => t >= ms;
    const sent = at(10000);

    return (
        <Screen clock={clock}>
            <Frame
                label="A candidate asks about pay, Parley hands the reply to the recruiter, the recruiter tells Parley what to say, approves the shorter answer and the candidate replies interested."
                t={t}
                duration={D}
                nav="search"
                activeSearch="Account Executive, Mid-Market"
                needs={sent ? 0 : 1}
                searches={BASE_SEARCHES.map((s) =>
                    s.title.startsWith("Account") ? { ...s, count: sent ? 0 : 1 } : s,
                )}
                top={
                    <>
                        <b>Account Executive, Mid-Market</b>
                        <span className="pd-sep">·</span>
                        <span>Live</span>
                        <I name="chevronDown" />
                    </>
                }
                composer={{
                    text: t < 4450 ? typed(ASK, t, 1500, 4200) : "",
                    placeholder: "Ask Parley to change the answer",
                    pressed: during(t, 4250, 4450),
                    chips: [
                        "Make it warmer",
                        "Offer two times for a call",
                        "Take over this thread",
                    ],
                }}
            >
                <Reveal on={at(150)}>
                    <div className="pd-in">
                        <div className="pd-card pd-hlcard">
                            <div className="pd-hl-h">
                                <I name="message" />
                                <b>Jordan Tate replied</b>
                                <span className="vd-tag hl">
                                    <I name="handoff" />
                                    Handed to you · asked about pay
                                </span>
                            </div>
                            <p className="vd-quote">
                                <small>
                                    Re: Account Executive, Mid-Market at Northwind · 11:20 AM
                                </small>
                                Thanks for reaching out! Is this role fully remote, and what's the
                                base salary?
                            </p>
                        </div>
                    </div>
                </Reveal>
                <Reveal on={at(4600)}>
                    <Me time="11:41 AM">{ASK}</Me>
                </Reveal>
                <Reveal on={during(t, 5100, 6300)}>
                    <Status>Rewriting the answer</Status>
                </Reveal>
                <Reveal on={at(6300)}>
                    <Parley role="Writer" time="11:41 AM">
                        <p className="pd-prose">
                            Here's the shorter answer, with your numbers as you gave them.
                        </p>
                        <div className="pd-card pd-hlcard">
                            <div className="pd-hl-h">
                                <I name="mail" />
                                <b>Answer to Jordan Tate</b>
                                <span>on the same email thread</span>
                            </div>
                            <div className="pd-mail">
                                <p>
                                    Hi Jordan, the base is{" "}
                                    <span className="vd-mark">$120k to $140k plus commission</span>,
                                    and the role is{" "}
                                    <span className="vd-mark">remote anywhere in Canada</span>.
                                    Would a 20-minute call on Thursday work?
                                </p>
                            </div>
                            <div className="pd-foot">
                                <span className="pd-foot-note vd-swap">
                                    <span className={sent ? "off" : ""}>
                                        Parley stopped the follow-ups to Jordan. The answer waits
                                        for you.
                                    </span>
                                    <span className={sent ? "vd-sentline" : "vd-sentline off"}>
                                        <I name="check" />
                                        Sent from your Gmail at 11:42 AM
                                    </span>
                                </span>
                                <Btn ghost>Not now</Btn>
                                <Btn icon="edit">Edit</Btn>
                                <Btn primary icon="send" pressed={during(t, 9700, 9950)}>
                                    Send answer
                                </Btn>
                            </div>
                        </div>
                    </Parley>
                </Reveal>
                <Reveal on={at(12600)}>
                    <div className="pd-in">
                        <div className="pd-card">
                            <div className="pd-hl-h">
                                <I name="message" />
                                <b>Jordan Tate replied</b>
                                <span className="vd-tag good">Interested</span>
                            </div>
                            <p className="vd-quote">
                                <small>11:58 AM</small>
                                Perfect, Thursday at 2 works for me.
                            </p>
                        </div>
                    </div>
                </Reveal>
                <Reveal on={at(14200)}>
                    <Parley role="Writer" time="11:58 AM">
                        <p className="pd-prose">
                            Jordan is interested. I've stopped the follow-ups and noted Thursday at
                            2 on their profile.
                        </p>
                    </Parley>
                </Reveal>
            </Frame>
        </Screen>
    );
}

const STALL_Q = "Which searches are stalling, and why?";
const STALL_DO = "Pause it, and lower the AE daily limit to 20.";
const PIPELINE = [
    { k: "Sourced", v: 64 },
    { k: "Approved", v: 22 },
    { k: "Contacted", v: 18 },
    { k: "Replied", v: 7 },
    { k: "Interested", v: 3 },
];

export function BriefVideo() {
    const D = 19000;
    const clock = useClock(D);
    const t = clock.t;
    const at = (ms: number) => t >= ms;
    const done = at(13000);
    const text = t < 4400 ? typed(STALL_Q, t, 1800, 3900) : typed(STALL_DO, t, 8800, 11200);

    return (
        <Screen clock={clock}>
            <Frame
                label="On Today, the recruiter asks the morning brief which searches are stalling, then tells Parley to pause one search and lower another's daily limit."
                t={t}
                duration={D}
                nav="today"
                needs={3}
                searches={BASE_SEARCHES.map((s) =>
                    s.title.startsWith("Staff") ? { ...s, state: done ? "paused" : "live" } : s,
                )}
                top={
                    <>
                        <b>Today</b>
                        <span className="pd-sep">·</span>
                        <span className="text-mute">Monday, December 1</span>
                    </>
                }
                composer={{
                    text: during(t, 4400, 8800) || at(11600) ? "" : text,
                    placeholder: "Ask about your searches or give an instruction",
                    pressed: during(t, 4200, 4400) || during(t, 11400, 11600),
                    chips: [
                        "What came in overnight?",
                        "Show me who needs an answer",
                        "Which drafts are oldest?",
                    ],
                }}
            >
                <Reveal on={at(150)}>
                    <Parley role="Morning brief" time="7:30 AM">
                        <p className="pd-prose">
                            Good morning, Avery. Two replies came in overnight and one intro is
                            waiting for you.
                        </p>
                        <div className="pd-card">
                            <div className="pd-hl-h">
                                <I name="chart" />
                                <b>Pipeline</b>
                                <span>all searches, last 30 days</span>
                            </div>
                            <div className="vd-stats">
                                {PIPELINE.map((p) => (
                                    <div key={p.k} className="vd-stat">
                                        <span>{p.k}</span>
                                        <span className="vd-stat-bar">
                                            <i style={{ width: `${String((p.v / 64) * 100)}%` }} />
                                        </span>
                                        <b>{p.v}</b>
                                    </div>
                                ))}
                            </div>
                        </div>
                    </Parley>
                </Reveal>
                <Reveal on={at(4500)}>
                    <Me time="8:02 AM">{STALL_Q}</Me>
                </Reveal>
                <Reveal on={during(t, 5000, 6300)}>
                    <Status>Looking across your searches</Status>
                </Reveal>
                <Reveal on={at(6300)}>
                    <Parley time="8:02 AM">
                        <p className="pd-prose">
                            Staff Product Designer. The last 40 people scored under your fit line of
                            85, and nobody has replied in 9 days. The other searches are on pace.
                        </p>
                        <div className="pd-card">
                            <div className="vd-row" style={{ borderTop: 0 }}>
                                <b>Lower the fit line</b>
                                <span>
                                    To 78, which would add about 12 people from what's already
                                    scored
                                </span>
                            </div>
                            <div className="vd-row">
                                <b>Pause the search</b>
                                <span>
                                    Nothing more is sourced or sent until you start it again
                                </span>
                            </div>
                        </div>
                    </Parley>
                </Reveal>
                <Reveal on={at(11700)}>
                    <Me time="8:04 AM">{STALL_DO}</Me>
                </Reveal>
                <Reveal on={during(t, 12100, 13000)}>
                    <Status>Updating two searches</Status>
                </Reveal>
                <Reveal on={at(13000)}>
                    <Parley time="8:04 AM">
                        <p className="pd-prose">Done.</p>
                        <div className="pd-card">
                            <div className="vd-row changed" style={{ borderTop: 0 }}>
                                <b>Staff Product Designer</b>
                                <span>
                                    <span className="vd-from">Live</span>
                                    <span className="vd-to">Paused</span>
                                </span>
                            </div>
                            <div className="vd-row changed">
                                <b>Account Executive daily limit</b>
                                <span>
                                    <span className="vd-from">30</span>
                                    <span className="vd-to">20 a day</span>
                                </span>
                            </div>
                        </div>
                    </Parley>
                </Reveal>
            </Frame>
        </Screen>
    );
}

const LENA = {
    initials: "LP",
    name: "Lena Park",
    role: "Design Systems Lead at Lumen · 8 yrs · Vancouver",
    fit: 91,
    hue: 160,
    source: "Our people data",
};
const MARCUS = {
    initials: "MH",
    name: "Marcus Hale",
    role: "Senior Product Designer at Tidewater · 7 yrs · Victoria",
    fit: 87,
    hue: 25,
    source: "Recruiter export",
};
const SOFIA = {
    initials: "SR",
    name: "Sofia Reyes",
    role: "Product Designer II at Bramble · 6 yrs · Remote, BC",
    fit: 86,
    hue: 280,
    source: "Our people data",
};
const TOM = {
    initials: "TB",
    name: "Tom Becker",
    role: "Senior Designer at Northgate · 9 yrs · Vancouver",
    fit: 85,
    hue: 205,
    source: "Profile PDF",
};
const SHORTLIST = [LENA, MARCUS, SOFIA, TOM];

const LENA_SHEET = {
    from: 2000,
    to: 5200,
    who: LENA,
    reasons: [
        {
            ok: true,
            text: "Led the Lumen design system across four products",
            why: "Matches a must-have",
        },
        { ok: true, text: "8 years in product design, 3 leading", why: "Matches seniority" },
        { ok: true, text: "Based in Vancouver", why: "Matches where to look" },
    ],
};
const MARCUS_SHEET = {
    from: 7000,
    to: 10000,
    who: MARCUS,
    reasons: [
        { ok: true, text: "7 years on B2B products", why: "Matches seniority" },
        { ok: true, text: "Based in Victoria, BC", why: "Matches where to look" },
        { ok: false, text: "No design system work found", why: "Missing a must-have" },
    ],
};
const SHEETS = [LENA_SHEET, MARCUS_SHEET];

export function ShortlistVideo() {
    const D = 18000;
    const clock = useClock(D);
    const t = clock.t;
    const at = (ms: number) => t >= ms;
    const sheet =
        SHEETS.find((s) => during(t, s.from, s.to)) ?? (t < 7000 ? LENA_SHEET : MARCUS_SHEET);
    const open = SHEETS.some((s) => during(t, s.from, s.to));
    const approved = [at(5200), false, at(13000), at(13000)];
    const checked = [at(5200), false, at(11200), at(11700)];
    const skipped = [false, at(10000), false, false];
    const focus = [during(t, 1500, 5200), during(t, 6500, 10000), false, false];
    const selected = (at(11200) ? 1 : 0) + (at(11700) ? 1 : 0);

    return (
        <Screen clock={clock}>
            <Frame
                label="The recruiter opens two candidates from a shortlist, reads the reasons behind each score, approves one, skips one, then approves the rest together."
                t={t}
                duration={D}
                nav="search"
                activeSearch="Staff Product Designer"
                needs={at(16000) ? 3 : 0}
                searches={BASE_SEARCHES.map((s) => ({
                    ...s,
                    count: s.title.startsWith("Account") ? 1 : undefined,
                }))}
                top={
                    <>
                        <b>Staff Product Designer</b>
                        <span className="pd-sep">·</span>
                        <span>Live</span>
                        <I name="chevronDown" />
                    </>
                }
                composer={{
                    text: "",
                    placeholder: "Ask about these people",
                    chips: ["Why is Marcus below Lena?", "Show the next five"],
                }}
                sheet={{
                    open,
                    content: (
                        <>
                            <div className="vd-sheet-h">
                                <Av initials={sheet.who.initials} hue={sheet.who.hue} />
                                <span>
                                    <b>{sheet.who.name}</b>
                                    <small>{sheet.who.role}</small>
                                </span>
                                <span className="vd-score">{sheet.who.fit}</span>
                            </div>
                            <span className="vd-sheet-k">Why this score</span>
                            <ul className="vd-reasons">
                                {sheet.reasons.map((r) => (
                                    <li key={r.text}>
                                        <span className={r.ok ? "ok" : "miss"}>
                                            <I name={r.ok ? "check" : "alert"} />
                                        </span>
                                        <span>
                                            {r.text}
                                            <small>{r.why}</small>
                                        </span>
                                    </li>
                                ))}
                            </ul>
                            <span className="vd-tag" style={{ alignSelf: "flex-start" }}>
                                Source: {sheet.who.source}
                            </span>
                            <div className="vd-sheet-foot">
                                <Btn ghost pressed={during(t, 9600, 9850)}>
                                    Skip
                                </Btn>
                                <Btn primary icon="check" pressed={during(t, 4800, 5050)}>
                                    Approve
                                </Btn>
                            </div>
                        </>
                    ),
                }}
            >
                <Reveal on={at(150)}>
                    <Parley role="Sourcer" time="10:15 AM">
                        <p className="pd-prose">
                            I scored 31 people. These four clear your fit line of 85.
                        </p>
                        <div className="pd-card pd-hlcard">
                            <div className="pd-hl-h">
                                <I name="users" />
                                <b>4 people to review</b>
                                <span>Staff Product Designer</span>
                            </div>
                            {SHORTLIST.map((p, i) => (
                                <div
                                    key={p.name}
                                    className={[
                                        "vd-person",
                                        focus[i] && "focus",
                                        skipped[i] && "skipped",
                                    ]
                                        .filter(Boolean)
                                        .join(" ")}
                                >
                                    <span className={checked[i] ? "vd-cb on" : "vd-cb"}>
                                        <I name="check" />
                                    </span>
                                    <Av initials={p.initials} hue={p.hue} />
                                    <span className="pd-person-t">
                                        <b>{p.name}</b>
                                        <small className="pd-ell">{p.role}</small>
                                    </span>
                                    <span>
                                        {approved[i] ? (
                                            <span className="vd-tag good">Approved</span>
                                        ) : null}
                                        {skipped[i] ? (
                                            <span className="vd-tag">Skipped</span>
                                        ) : null}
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
                                <span className="pd-foot-note">
                                    {at(13000)
                                        ? "3 approved. Parley is finding their work emails."
                                        : `${String(selected)} selected`}
                                </span>
                                <Btn ghost>Skip selected</Btn>
                                <Btn primary icon="check" pressed={during(t, 12600, 12850)}>
                                    Approve selected
                                </Btn>
                            </div>
                        </div>
                    </Parley>
                </Reveal>
                <Reveal on={during(t, 14000, 16000)}>
                    <Status>Finding and checking work emails</Status>
                </Reveal>
                <Reveal on={at(16000)}>
                    <Parley role="Writer" time="10:19 AM">
                        <p className="pd-prose">
                            Intros for Lena, Sofia and Tom are ready for you in Needs you.
                        </p>
                    </Parley>
                </Reveal>
            </Frame>
        </Screen>
    );
}

const RULE_ASK = "Don't send anything on weekends, and keep it to 20 emails a day.";

export function RulesVideo() {
    const D = 17000;
    const clock = useClock(D);
    const t = clock.t;
    const at = (ms: number) => t >= ms;
    const applied = at(8600);
    const onRulesPage = at(10400);

    // In the chat card the rows show old and new values; on the Ground rules page, only the new
    // value with a note that it just changed.
    const rules = (diff: boolean) => (
        <div className="vd-rows">
            <div className="vd-row" style={{ borderTop: 0 }}>
                <b>Approval</b>
                <span>Every message, before it sends</span>
            </div>
            <div className="vd-row changed">
                <b>Daily limit</b>
                <span>
                    {diff ? <span className="vd-from">30 emails</span> : null}
                    <span className="vd-to">20 emails</span>
                    {diff ? null : <span className="vd-tag hl ml-[0.8cqw]">Changed just now</span>}
                </span>
            </div>
            <div className="vd-row changed">
                <b>Quiet hours</b>
                <span>
                    {diff ? <span className="vd-from">18:30 to 08:30</span> : null}
                    <span className="vd-to">18:30 to 08:30, and all weekend</span>
                    {diff ? null : <span className="vd-tag hl ml-[0.8cqw]">Changed just now</span>}
                </span>
            </div>
        </div>
    );

    return (
        <Screen clock={clock}>
            <Frame
                label="The recruiter asks Parley to stop weekend sends and lower the daily limit. Parley shows the change, the recruiter applies it, and the Ground rules page shows the new rules."
                t={t}
                duration={D}
                nav={onRulesPage ? "rules" : "today"}
                needs={3}
                searches={BASE_SEARCHES}
                top={
                    onRulesPage ? (
                        <b>Ground rules</b>
                    ) : (
                        <>
                            <b>Today</b>
                            <span className="pd-sep">·</span>
                            <span className="text-mute">Monday, December 1</span>
                        </>
                    )
                }
                composer={
                    onRulesPage
                        ? null
                        : {
                              text: t < 4300 ? typed(RULE_ASK, t, 1000, 3900) : "",
                              placeholder: "Ask about your searches or give an instruction",
                              pressed: during(t, 4100, 4300),
                              chips: [
                                  "What are my ground rules?",
                                  "Who's on my never-contact list?",
                              ],
                          }
                }
                overlay={
                    <div className={during(t, 10600, 14500) ? "vd-toast on" : "vd-toast"}>
                        <I name="check" />
                        Ground rules updated for every search
                    </div>
                }
            >
                {onRulesPage ? (
                    <div className="vd-rules">
                        <h2>Ground rules</h2>
                        <p>
                            These apply to every search. Parley checks them before anything sends.
                        </p>
                        <div className="pd-card">
                            {rules(false)}
                            <div className="vd-row">
                                <b>Hand-offs</b>
                                <span>
                                    Questions about pay, and anyone who asks to talk to a person
                                </span>
                            </div>
                            <div className="vd-row">
                                <b>Never contact</b>
                                <span>14 addresses</span>
                            </div>
                        </div>
                    </div>
                ) : (
                    <>
                        <Reveal on={at(150)}>
                            <Parley role="Morning brief" time="7:30 AM">
                                <p className="pd-prose">
                                    Good morning, Avery. Nothing is waiting on a decision from you
                                    right now.
                                </p>
                            </Parley>
                        </Reveal>
                        <Reveal on={at(4400)}>
                            <Me time="9:11 AM">{RULE_ASK}</Me>
                        </Reveal>
                        <Reveal on={during(t, 4900, 5900)}>
                            <Status>Checking your ground rules</Status>
                        </Reveal>
                        <Reveal on={at(5900)}>
                            <Parley time="9:11 AM">
                                <p className="pd-prose">
                                    Here's the change. It applies to every search.
                                </p>
                                <div className="pd-card">
                                    <div className="pd-hl-h">
                                        <I name="shield" />
                                        <b>Ground rules</b>
                                        <span>2 changes</span>
                                    </div>
                                    {rules(true)}
                                    <div className="pd-foot">
                                        <span className="pd-foot-note vd-swap">
                                            <span className={applied ? "off" : ""}>
                                                Nothing changes until you apply it.
                                            </span>
                                            <span
                                                className={
                                                    applied ? "vd-sentline" : "vd-sentline off"
                                                }
                                            >
                                                <I name="check" />
                                                Applied at 9:12 AM
                                            </span>
                                        </span>
                                        <Btn ghost>Not now</Btn>
                                        <Btn primary icon="check" pressed={during(t, 8300, 8550)}>
                                            Apply
                                        </Btn>
                                    </div>
                                </div>
                            </Parley>
                        </Reveal>
                    </>
                )}
            </Frame>
        </Screen>
    );
}
