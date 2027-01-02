/* Security and data: how Parley handles sign-in, Gmail, LinkedIn, keys, candidate data and
   deletion. A row of commitments up top, then one section per area with an icon on every point. */

import { PRIVACY_EMAIL } from "@/lib/site";
import { Icon, type IconName } from "@/ui/Icon";
import { Link } from "@/ui/Link";

import { PageHead, SiteLayout, StartBand } from "./SiteLayout";

const link =
    "font-medium text-ink underline decoration-line2 underline-offset-[3px] hover:decoration-ink";

const COMMITMENTS: { icon: IconName; title: string; body: string }[] = [
    {
        icon: "userCheck",
        title: "Nothing sends without you",
        body: "Every email and LinkedIn message waits for your approval, unless you change that for a search.",
    },
    {
        icon: "eyeOff",
        title: "Your Google and LinkedIn passwords stay with them",
        body: "Parley never sees or stores your Google or LinkedIn password.",
    },
    {
        icon: "ban",
        title: "Not used to train AI",
        body: "Your mail, LinkedIn messages and candidates are never used to train AI models.",
    },
    {
        icon: "trash",
        title: "Yours to delete",
        body: "Closing your account removes everything it holds, including connections and files.",
    },
];

interface Point {
    icon: IconName;
    text: string;
}
interface Section {
    id: string;
    icon: IconName;
    title: string;
    summary: string;
    points: Point[];
}

const SECTIONS: Section[] = [
    {
        id: "sign-in",
        icon: "lock",
        title: "Signing in",
        summary: "A password, an emailed code or Google, checked on every request.",
        points: [
            {
                icon: "mail",
                text: "You sign in with a password, a one-time email code or Google. Your password is held by our sign-in provider, Neon, and Parley's own database never stores it.",
            },
            {
                icon: "key",
                text: "Every request carries a short-lived sign-in token, and Parley checks it before doing anything with your data.",
            },
            {
                icon: "shield",
                text: "Every query is limited to your own data, and an automated test checks that one account can't reach another's.",
            },
        ],
    },
    {
        id: "gmail",
        icon: "mail",
        title: "Your Gmail",
        summary: "Sends what you approve and reads only the threads Parley started.",
        points: [
            {
                icon: "link",
                text: "Connecting Gmail is separate from signing in and asks for two permissions: sending email and reading email.",
            },
            {
                icon: "send",
                text: "Parley sends only the emails you approve, or the follow-ups you've told a search to send on schedule.",
            },
            {
                icon: "inbox",
                text: "It reads new mail only to find replies, bounces and opt-outs on its own threads. Other mail is skipped and not stored.",
            },
            {
                icon: "ban",
                text: "Gmail data isn't sold, used for ads or used to train AI, under Google's API Services User Data Policy and its Limited Use requirements.",
            },
            {
                icon: "unlink",
                text: "Disconnect Gmail in Settings at any time, and remove Parley from your Google account's third-party access page.",
            },
        ],
    },
    {
        id: "linkedin",
        icon: "linkedin",
        title: "Your LinkedIn",
        summary: "Messages from your own account, only the ones you approve.",
        points: [
            {
                icon: "link",
                text: "Connect your LinkedIn account in Settings. Parley doesn't see or store your LinkedIn password.",
            },
            {
                icon: "send",
                text: "Parley sends only the connection requests and messages you approve, from your account, within a daily limit you set.",
            },
            {
                icon: "message",
                text: "It reads only the conversations it started, to bring replies into the search. Your other LinkedIn messages aren't stored.",
            },
            {
                icon: "gauge",
                text: "LinkedIn has its own rules on automated activity. Keep daily limits modest; the Terms explain your responsibilities.",
            },
            {
                icon: "unlink",
                text: "Disconnect LinkedIn in Settings at any time, and Parley stops sending and reading straight away.",
            },
        ],
    },
    {
        id: "keys",
        icon: "key",
        title: "Keys and connections",
        summary: "Encrypted at rest and never shown again.",
        points: [
            {
                icon: "lock",
                text: "Your Gmail grant and LinkedIn connection are encrypted before they're stored.",
            },
            {
                icon: "eyeOff",
                text: "A stored key is never shown again. Settings shows only the provider, its status and the last four characters.",
            },
            {
                icon: "refresh",
                text: "When a provider stops accepting a key or connection, Parley marks it failed and asks you to reconnect.",
            },
        ],
    },
    {
        id: "candidates",
        icon: "users",
        title: "Candidates",
        summary: "Sourced openly, contacted carefully, removed on request.",
        points: [
            {
                icon: "layers",
                text: "Every candidate records where they came from: an import, a pasted profile or our people data.",
            },
            { icon: "mail", text: "Every email address is checked before anything is sent to it." },
            {
                icon: "file",
                text: "Every email has an unsubscribe link and your postal address in its footer, as CAN-SPAM and Canada's anti-spam law expect.",
            },
            {
                icon: "ban",
                text: "Anyone who opts out, bounces or complains goes on your never-contact list for email and LinkedIn, across every search.",
            },
            {
                icon: "scale",
                text: "Fit scores use job-related evidence only, and a person decides who is contacted.",
            },
        ],
    },
    {
        id: "assistant",
        icon: "sparkle",
        title: "The assistant",
        summary: "Runs on Claude, scoped to the search you're in.",
        points: [
            {
                icon: "server",
                text: "Parley's assistant runs on Claude through Anthropic's API. Anthropic doesn't train its models on API data.",
            },
            {
                icon: "eyeOff",
                text: "It sees only the search you're working in: the plan, the candidates' profiles and that search's messages.",
            },
            {
                icon: "gauge",
                text: "Each search has a daily limit on assistant use, so a runaway task can't keep working without you.",
            },
        ],
    },
    {
        id: "data",
        icon: "database",
        title: "Where data lives",
        summary:
            "Hosted with established cloud providers, with your files private to your account.",
        points: [
            {
                icon: "server",
                text: "Parley and its database run with established cloud providers. The Privacy Policy names each one.",
            },
            {
                icon: "file",
                text: "Files you upload, such as job descriptions and profile PDFs, sit in a private folder for your account.",
            },
            {
                icon: "bug",
                text: "Errors go to our error monitoring service with the account they happened in, so we can fix them.",
            },
        ],
    },
];

const navItem =
    "flex items-center gap-2.5 rounded-lg px-2 py-1.5 text-mute hover:bg-soft hover:text-ink";

export function Security() {
    return (
        <SiteLayout title="Security and data" path="/security">
            <PageHead
                eyebrow="Security and data"
                title="How Parley handles your accounts and your candidates"
                lede="Parley sends from your Gmail and LinkedIn and works with people's profiles. Here is what it can do with each, and what it doesn't."
            />

            <section
                aria-label="Commitments"
                className="mx-auto max-w-[1180px] px-4 pb-16 sm:px-6 md:pb-20"
            >
                <ul className="m-0 grid list-none gap-px overflow-hidden rounded-[22px] border border-line bg-line p-0 sm:grid-cols-2 lg:grid-cols-4">
                    {COMMITMENTS.map((c) => (
                        <li key={c.title} className="bg-card p-6 sm:p-7">
                            <span className="mb-5 grid size-11 place-items-center rounded-full bg-pri text-pri-ink">
                                <Icon name={c.icon} size={19} />
                            </span>
                            <h2 className="m-0 mb-1.5 text-[16px] font-semibold">{c.title}</h2>
                            <p className="m-0 text-[14.5px] leading-[1.55] text-mute">{c.body}</p>
                        </li>
                    ))}
                </ul>
            </section>

            <section className="border-t border-line">
                <div className="mx-auto grid max-w-[1180px] gap-12 px-4 py-16 sm:px-6 md:py-24 lg:grid-cols-[200px_minmax(0,1fr)] lg:gap-14">
                    <nav aria-label="On this page" className="hidden lg:block">
                        <div className="sticky top-8">
                            <p className="m-0 mb-3 px-2 text-[13px] font-medium text-faint">
                                On this page
                            </p>
                            <ul className="m-0 flex list-none flex-col gap-0.5 p-0 text-[14px]">
                                {SECTIONS.map((s) => (
                                    <li key={s.id}>
                                        <a href={`#${s.id}`} className={navItem}>
                                            <Icon name={s.icon} size={15} />
                                            {s.title}
                                        </a>
                                    </li>
                                ))}
                                <li>
                                    <a href="#deleting" className={navItem}>
                                        <Icon name="trash" size={15} />
                                        Deleting your data
                                    </a>
                                </li>
                            </ul>
                        </div>
                    </nav>

                    <div className="flex flex-col gap-5">
                        {SECTIONS.map((s) => (
                            <article
                                key={s.id}
                                id={s.id}
                                className="scroll-mt-8 rounded-[22px] border border-line bg-card"
                            >
                                <header className="flex items-center gap-4 border-b border-line px-6 py-5 sm:px-8">
                                    <span className="grid size-12 flex-none place-items-center rounded-[14px] border border-line bg-side text-ink">
                                        <Icon name={s.icon} size={21} />
                                    </span>
                                    <div className="min-w-0">
                                        <h2 className="m-0 text-[19px] font-semibold">{s.title}</h2>
                                        <p className="m-0 mt-0.5 text-[14.5px] text-mute">
                                            {s.summary}
                                        </p>
                                    </div>
                                </header>
                                <ul className="m-0 grid list-none gap-x-8 gap-y-5 p-6 sm:p-8 md:grid-cols-2">
                                    {s.points.map((p) => (
                                        <li
                                            key={p.text}
                                            className="flex gap-3.5 text-[15px] leading-[1.6] text-mute"
                                        >
                                            <span className="mt-0.5 grid size-7 flex-none place-items-center rounded-[8px] bg-soft text-ink">
                                                <Icon name={p.icon} size={15} />
                                            </span>
                                            <span>{p.text}</span>
                                        </li>
                                    ))}
                                </ul>
                            </article>
                        ))}

                        <article
                            id="deleting"
                            className="scroll-mt-8 rounded-[22px] border border-line bg-side p-6 sm:p-8"
                        >
                            <div className="mb-4 flex items-center gap-4">
                                <span className="grid size-12 flex-none place-items-center rounded-[14px] border border-line bg-card">
                                    <Icon name="trash" size={21} />
                                </span>
                                <h2 className="m-0 text-[19px] font-semibold">
                                    Deleting your data
                                </h2>
                            </div>
                            <p className="m-0 text-[15px] leading-[1.65] text-mute">
                                When your account is deleted, everything it owns goes with it:
                                searches, candidates, messages, the activity log, your Gmail and
                                LinkedIn connections, the never-contact list and uploaded files. To
                                delete your account, or if you're a candidate who wants your details
                                removed, write to{" "}
                                <a href={`mailto:${PRIVACY_EMAIL}`} className={link}>
                                    {PRIVACY_EMAIL}
                                </a>
                                . The{" "}
                                <Link to="/privacy" className={link}>
                                    Privacy Policy
                                </Link>{" "}
                                has the details.
                            </p>
                        </article>

                        <p className="m-0 mt-4 flex flex-wrap items-center justify-center gap-x-2 gap-y-1 text-center text-[14.5px] text-mute">
                            <Icon name="bug" size={15} />
                            Found a security issue? Write to
                            <a href={`mailto:${PRIVACY_EMAIL}`} className={link}>
                                {PRIVACY_EMAIL}
                            </a>
                        </p>
                    </div>
                </div>
            </section>

            <StartBand />
        </SiteLayout>
    );
}
