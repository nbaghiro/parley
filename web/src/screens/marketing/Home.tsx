/* The home page: a short headline, the product demo on a painted landscape, the three steps, a
   sample search for each kind of role, four product videos on their own landscapes, the controls
   and a closing call to action. */

import { PLAN } from "@/lib/site";
import { BriefVideo, ReplyVideo, RulesVideo, ShortlistVideo } from "@/screens/videos/flows";
import { Link } from "@/ui/Link";

import { ControlsBlock } from "./ControlsBlock";
import { ProductDemo } from "./ProductDemo";
import { RolesBand } from "./RolesBand";
import { SiteLayout } from "./SiteLayout";

const HEADLINE = "Agentic recruiting, under your rules.";
const LEDE =
    "Parley's agents find and score candidates, then draft emails for you to approve and LinkedIn messages for you to send.";

const CHAPTERS = [
    {
        label: "01 · Plan",
        title: "Start with the role",
        body: "Describe who you're hiring in the chat, or paste or attach a job description. Parley replies with a plan you can edit before anything runs.",
    },
    {
        label: "02 · Review",
        title: "See who clears your bar",
        body: "Each candidate comes with a fit score and the reasons behind it. You approve the people worth contacting.",
    },
    {
        label: "03 · Approve",
        title: "Approve every message",
        body: "Emails go out from your Gmail only after you approve them, and LinkedIn notes and InMails are drafted for you to send yourself. Replies come back into the same conversation, and you paste in the ones from LinkedIn.",
    },
];

const SHOWCASE = [
    {
        title: "Review a shortlist",
        tone: "dawn",
        body: "Open a candidate to see the reasons behind their score, approve or skip them, and approve the rest together.",
        Video: ShortlistVideo,
    },
    {
        title: "Rewrite a reply in chat",
        tone: "frost",
        body: "A candidate asks about pay and Parley hands it over. Tell Parley what to say, approve the shorter answer, and the candidate replies.",
        Video: ReplyVideo,
    },
    {
        title: "Ask the morning brief",
        tone: "dusk",
        body: "Ask which searches are stalling and why, then pause one search and lower another's daily limit in one message.",
        Video: BriefVideo,
    },
    {
        title: "Change ground rules in chat",
        tone: "gold",
        body: "Ask for no weekend sends and a lower daily limit. Parley shows the change, you apply it, and Ground rules updates.",
        Video: RulesVideo,
    },
];

export function Home() {
    return (
        <SiteLayout path="/">
            <div className="mx-wrap">
                <section id="top" className="mx-hero" aria-labelledby="hero-title">
                    <h1 id="hero-title" className="mx-display">
                        {HEADLINE}
                    </h1>
                    <p className="mx-lead">{LEDE}</p>
                    <div className="mx-actions">
                        <Link className="mx-btn dark lg" to="/signup">
                            Start your {PLAN.trialDays}-day trial
                        </Link>
                        <Link className="mx-btn line lg" to="/how-it-works">
                            How it works
                        </Link>
                    </div>
                </section>

                <section className="mx-band ridge" aria-label="Product demo">
                    <ProductDemo />
                </section>

                <ol className="mx-steps" aria-label="What the demo shows">
                    {CHAPTERS.map((c) => (
                        <li key={c.label}>
                            <span className="n">{c.label}</span>
                            <h3 className="mx-h3" style={{ marginTop: 6 }}>
                                {c.title}
                            </h3>
                            <p className="mx-body">{c.body}</p>
                        </li>
                    ))}
                </ol>

                <section className="mx-section" aria-labelledby="roles">
                    <h2 id="roles" className="mx-h2">
                        For any role you hire for
                    </h2>
                    <p className="mx-lead">
                        Parley scores people against the criteria you agree on, so the same flow
                        works for a sales hire, a clinic role or an engineering team.
                    </p>
                    <div className="mx-band short ridge t-signin rb-band">
                        <RolesBand />
                    </div>
                    <p className="rb-note">People and scores shown here are samples.</p>
                </section>
            </div>

            <div className="mx-wrap">
                <section className="mx-section" aria-labelledby="flows">
                    <h2 id="flows" className="mx-h2">
                        Most of the work happens in one conversation
                    </h2>
                    <p className="mx-lead">
                        You talk to Parley the way you'd brief a colleague. Each of these is a real
                        flow in the app.
                    </p>
                </section>
                {SHOWCASE.map(({ title, body, tone, Video }, i) => (
                    <section
                        key={title}
                        className={`mx-split${i % 2 ? " flip" : ""}`}
                        style={{ marginTop: i ? 96 : 56 }}
                        aria-label={title}
                    >
                        <div>
                            <span style={{ color: "var(--faint)", fontSize: 14 }}>0{i + 1}</span>
                            <h3
                                className="mx-h2"
                                style={{ fontSize: "clamp(26px,2.4vw,34px)", marginTop: 8 }}
                            >
                                {title}
                            </h3>
                            <p className="mx-lead" style={{ fontSize: 18 }}>
                                {body}
                            </p>
                        </div>
                        <div className={`mx-band short ridge t-${tone}`}>
                            <Video />
                        </div>
                    </section>
                ))}

                <section className="mx-section" aria-labelledby="control">
                    <h2 id="control" className="mx-h2">
                        Parley does the legwork. Decisions stay with you.
                    </h2>
                    <p className="mx-lead">
                        Your rules apply to every search. You can change them from the conversation
                        or in Ground rules.
                    </p>
                    <ControlsBlock />
                </section>

                <section
                    id="start"
                    className="mx-cta mx-center on-ridge"
                    aria-labelledby="start-title"
                >
                    <h2 id="start-title" className="mx-h2">
                        Try it on a role you're hiring for now
                    </h2>
                    <p className="mx-lead">
                        {PLAN.trialDays} days free, then ${PLAN.monthly} per recruiter per month.
                        Connect Gmail, describe the role, and approve the first people Parley finds.
                    </p>
                    <div className="mx-actions">
                        <Link className="mx-btn dark lg" to="/signup">
                            Start your {PLAN.trialDays}-day trial
                        </Link>
                        <Link className="mx-btn line lg" to="/pricing">
                            See pricing
                        </Link>
                    </div>
                </section>
            </div>
        </SiteLayout>
    );
}
