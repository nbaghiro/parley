/* Pricing: the one plan, what it includes, what costs extra and the questions people ask first. */

import { PRIMARY } from "@/screens/marketing/copy";
import { PageHead, SiteLayout, StartBand } from "@/screens/marketing/SiteLayout";
import { PLAN, SUPPORT_EMAIL } from "@/lib/site";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";

const INCLUDED = [
  "Unlimited searches, each with its own conversation and plan",
  "Search plans, fit scores and the reasons behind each score",
  "Imports from LinkedIn Recruiter, Sales Navigator, your connections export and profile PDFs",
  "People Data Labs and Apollo searches on your own key",
  "Work email finding and verification before every send",
  "Intros and follow-ups sent from your Gmail, up to 200 a day",
  "Connection requests and messages from your own LinkedIn account",
  "Replies read and sorted, with answers drafted for you to approve",
  "The morning brief and the Needs you queue",
];

const FAQ = [
  {
    q: "How does the trial work?",
    a: `Your ${PLAN.trialDays}-day trial starts when you create an account and includes everything in the plan. Before it ends, Parley asks you to choose monthly or annual billing. If you don't, your searches pause and nothing more is sent. Your searches and candidates stay in your account until you delete it.`,
  },
  {
    q: "What do I need to get started?",
    a: "A Gmail or Google Workspace address to send email from, and the role you're hiring for. Connect your LinkedIn account in Settings to message people there too. You can describe the role in the chat or paste a job description. Outlook isn't supported yet.",
  },
  {
    q: "Does Parley work with LinkedIn?",
    a: "Yes. Connect your LinkedIn account in Settings and Parley drafts connection requests and messages for you to approve, sent from your own account, with replies coming back into the search. You can also bring people in from LinkedIn Recruiter, Sales Navigator and profile PDFs.",
  },
  {
    q: "Do I need a People Data Labs or Apollo account?",
    a: "No. You can add people from LinkedIn exports, profile PDFs or pasted profile text. If you have a People Data Labs or Apollo plan, add its key in Settings and Parley searches it for you. Those providers bill you directly.",
  },
  {
    q: "Is email finding and verification extra?",
    a: "No. Parley finds work email addresses and checks them before every send at no extra cost.",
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
        lede={`Every feature, for one recruiter or hiring manager. Your ${PLAN.trialDays}-day trial starts when you sign up.`}
      />

      <section className="mx-auto max-w-[1080px] px-4 pb-20 sm:px-6 md:pb-28">
        <div className="grid overflow-hidden rounded-[24px] border border-line bg-card shadow-[var(--comp)] md:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
          <div className="flex flex-col border-b border-line bg-side p-8 sm:p-10 md:border-r md:border-b-0">
            <p className="m-0 mb-6 text-[15px] font-semibold">{PLAN.name}</p>
            <p className="m-0 flex items-baseline gap-2">
              <span className="font-prose text-[64px] leading-none tracking-[-0.03em]">${PLAN.monthly}</span>
              <span className="text-[15px] text-mute">per month</span>
            </p>
            <p className="m-0 mt-3 text-[15px] leading-[1.6] text-mute">
              Per recruiter, billed monthly. Or ${PLAN.annual} a year, which is two months free.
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
            <div className="mt-8 border-t border-line pt-6">
              <p className="m-0 mb-2 text-[14px] font-semibold">Not included</p>
              <p className="m-0 text-[14.5px] leading-[1.6] text-mute">
                A People Data Labs or Apollo subscription, if you want Parley to search them. You bring your own key and
                the provider bills you.
              </p>
            </div>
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
              <div key={f.q} className={`border-t border-line py-6 ${i === FAQ.length - 1 ? "border-b" : ""}`}>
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
