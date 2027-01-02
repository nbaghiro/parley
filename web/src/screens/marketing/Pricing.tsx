/* Pricing: the one plan, what it includes, what costs extra and the questions people ask first. */

import { PLAN, SUPPORT_EMAIL } from "@/lib/site";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";

import { PRIMARY, PageHead, SiteLayout, StartBand } from "./SiteLayout";

const INCLUDED = [
    "Unlimited searches, each with its own conversation and plan",
    "Search plans, fit scores and the reasons behind each score",
    "Imports from LinkedIn Recruiter, Sales Navigator, your connections export and profile PDFs",
    "People search across our data on 850M+ people, within each search's allowance",
    "Email finding and verification before every send",
    "Intros and follow-ups sent from your Gmail, up to 200 a day",
    "LinkedIn connection notes and InMails drafted for you to send from your own account",
    "Replies read and sorted, with answers drafted for you to approve",
    "The morning brief and the Needs you queue",
];

const FAQ = [
    {
        q: "How does the trial work?",
        a: `Your ${String(PLAN.trialDays)}-day trial starts when you create an account and includes everything in the plan. Before it ends, Parley asks you to choose monthly or annual billing. If you don't, your searches pause and nothing more is sent. Your searches and candidates stay in your account until you delete it.`,
    },
    {
        q: "What do I need to get started?",
        a: "A Gmail or Google Workspace address to send email from, and the role you're hiring for. Parley also drafts LinkedIn notes and InMails for you to send from your own account. You can describe the role in the chat or paste a job description. Outlook isn't supported yet.",
    },
    {
        q: "Does Parley work with LinkedIn?",
        a: "Yes. Parley drafts connection notes and InMails, and you copy them, send them from your own LinkedIn account and mark them sent. Parley doesn't connect to LinkedIn, so you paste replies into the search and Parley reads them with the rest. Sending from LinkedIn through Parley is planned for later. You can also bring people in from LinkedIn Recruiter, Sales Navigator and profile PDFs.",
    },
    {
        q: "Do I need my own people data subscription?",
        a: "No. Parley searches its own people data, covering 850M+ people, and each search has an allowance of lookups you can raise. You can also add people from LinkedIn exports, profile PDFs or pasted profile text.",
    },
    {
        q: "Is email finding and verification extra?",
        a: "No. Parley finds email addresses and checks them before every send at no extra cost.",
    },
    {
        q: "What kinds of roles does Parley work for?",
        a: "Any role you can describe. Parley scores people against the criteria you agree on in the plan, so it works for sales, healthcare, operations, finance and engineering hires alike.",
    },
    {
        q: "Can I cancel?",
        a: "Yes, at any time from Settings. You keep access until the end of the period you've paid for, and you won't be charged again.",
    },
    {
        q: "Is there a plan for teams?",
        a: `Each account is for one recruiter or hiring manager today. If you'd like Parley for a team, write to ${SUPPORT_EMAIL}.`,
    },
    {
        q: "What currency are prices in?",
        a: "US dollars. Sales taxes are added where they apply.",
    },
];

export function Pricing() {
    return (
        <SiteLayout title="Pricing" path="/pricing">
            <PageHead
                eyebrow="Pricing"
                title="One plan with everything in it"
                lede={`Every feature, for one recruiter or hiring manager. Your ${String(PLAN.trialDays)}-day trial starts when you sign up.`}
            />

            <section className="mx-auto max-w-[1080px] px-4 pb-20 sm:px-6 md:pb-28">
                <div className="grid overflow-hidden rounded-[24px] border border-line bg-card shadow-[var(--comp)] md:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
                    <div className="flex flex-col border-b border-line bg-side p-8 sm:p-10 md:border-r md:border-b-0">
                        <p className="m-0 mb-6 text-[15px] font-semibold">{PLAN.name}</p>
                        <p className="m-0 flex items-baseline gap-2">
                            <span className="font-prose text-[64px] leading-none tracking-[-0.03em]">
                                ${PLAN.monthly}
                            </span>
                            <span className="text-[15px] text-mute">per month</span>
                        </p>
                        <p className="m-0 mt-3 text-[15px] leading-[1.6] text-mute">
                            Per recruiter, billed monthly. Or ${PLAN.annual} a year, which is two
                            months free.
                        </p>
                        <div className="mt-8 md:mt-auto md:pt-10">
                            <Link to="/signup" className={`${PRIMARY} w-full`}>
                                Start your {PLAN.trialDays}-day trial
                            </Link>
                            <p className="m-0 mt-3 text-center text-[13px] text-faint">
                                Prices in {PLAN.currency}. Taxes added where they apply.
                            </p>
                        </div>
                    </div>
                    <div className="p-8 sm:p-10">
                        <p className="m-0 mb-5 text-[15px] font-semibold">Included</p>
                        <ul className="m-0 flex list-none flex-col gap-3.5 p-0">
                            {INCLUDED.map((item) => (
                                <li key={item} className="flex gap-3 text-[15px] leading-[1.5]">
                                    <span className="mt-0.5 grid size-5 flex-none place-items-center rounded-full bg-soft2 text-ink">
                                        <Icon name="check" size={12} stroke={2.2} />
                                    </span>
                                    {item}
                                </li>
                            ))}
                        </ul>
                    </div>
                </div>
            </section>

            <section className="border-t border-line">
                <div className="mx-auto grid max-w-[1180px] gap-10 px-4 py-20 sm:px-6 md:grid-cols-[minmax(0,4fr)_minmax(0,8fr)] md:gap-16 md:py-28">
                    <h2 className="m-0 font-prose text-[34px] leading-[1.1] font-normal tracking-[-0.02em] sm:text-[44px]">
                        Questions
                    </h2>
                    <dl className="m-0">
                        {FAQ.map((f, i) => (
                            <div
                                key={f.q}
                                className={`border-t border-line py-6 ${i === FAQ.length - 1 ? "border-b" : ""}`}
                            >
                                <dt className="mb-2 text-[16px] font-semibold">{f.q}</dt>
                                <dd className="m-0 text-[15px] leading-[1.65] text-mute">{f.a}</dd>
                            </div>
                        ))}
                    </dl>
                </div>
            </section>

            <StartBand />
        </SiteLayout>
    );
}
