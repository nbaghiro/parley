/* The Terms of Service. */

import { COMPANY, PLAN, SUPPORT_EMAIL } from "@/lib/site";
import { Link } from "@/ui/Link";

import { B, LegalPage, List, Mail, P, type LegalSection } from "./LegalPage";

const link = "font-medium text-ink underline decoration-line2 underline-offset-[3px]";

const SECTIONS: LegalSection[] = [
    {
        id: "agreement",
        title: "The agreement",
        body: (
            <>
                <P>
                    These terms are an agreement between you and {COMPANY.legalName} ("we", "us")
                    for your use of Parley. By creating an account, you agree to them. If you use
                    Parley for a company, you agree on its behalf and confirm you're allowed to.
                </P>
                <P>
                    Parley is for recruiting and hiring by businesses and professionals. You must be
                    at least 18 to use it, and you're responsible for following the employment,
                    privacy and email laws that apply where you hire.
                </P>
            </>
        ),
    },
    {
        id: "account",
        title: "Your account",
        body: (
            <P>
                Keep your account details accurate and your sign-in secure. You're responsible for
                what happens in your account. Each account is for one person; don't share it. Tell
                us at <Mail to={SUPPORT_EMAIL} /> if you think someone else has used it.
            </P>
        ),
    },
    {
        id: "billing",
        title: "Trial, plans and billing",
        body: (
            <>
                <List
                    items={[
                        <>
                            <B>Trial.</B> Your {PLAN.trialDays}-day trial starts when you create
                            your account and includes every feature. To keep using Parley after it,
                            choose a plan. If you don't, your searches pause and nothing more is
                            sent.
                        </>,
                        <>
                            <B>Price.</B> ${PLAN.monthly} per user per month, or ${PLAN.annual} per
                            user per year, in {PLAN.currency}. Prices don't include taxes; you're
                            responsible for any that apply to your purchase.
                        </>,
                        <>
                            <B>Renewal.</B> Plans renew automatically at the end of each month or
                            year and are charged to your payment method on file until you cancel.
                            Our payment processor, Stripe, charges your card and emails you a
                            receipt for each payment. If you choose a plan during your trial, the
                            first payment is taken when the trial ends.
                        </>,
                        <>
                            <B>Cancelling.</B> You can cancel at any time from Billing in Settings,
                            which opens Stripe's billing page for your account. Your plan stays
                            active until the end of the period you've paid for, and you won't be
                            charged again.
                        </>,
                        <>
                            <B>Refunds.</B> Payments aren't refundable, except where the law
                            requires.
                        </>,
                        <>
                            <B>Price changes.</B> We'll tell you by email at least 30 days before a
                            price change applies to you, and it takes effect from your next renewal.
                        </>,
                    ]}
                />
            </>
        ),
    },
    {
        id: "outreach",
        title: "Your responsibilities for outreach",
        body: (
            <>
                <P>
                    Messages sent through Parley go from your own mailbox and are sent by you.
                    You're responsible for them and for the people you choose to contact. In
                    particular, you agree to:
                </P>
                <List
                    items={[
                        "follow the laws that apply to your outreach and hiring, including CAN-SPAM, Canada's Anti-Spam Legislation, privacy laws and employment and anti-discrimination laws;",
                        "have a lawful basis for contacting each person and for the information you add about them;",
                        "keep your real name and postal address in your email footer, and honour opt-outs;",
                        "follow LinkedIn's User Agreement and its limits when you send the LinkedIn notes and InMails Parley drafts;",
                        "review what you approve: drafts, answers and changes to a search's plan;",
                        "not base searches or scoring on protected characteristics, such as race, religion, sex, age, disability or national origin;",
                        "use Parley only for recruiting, and not for marketing, sales prospecting or bulk unsolicited email.",
                    ]}
                />
                <P>
                    Parley helps by checking every send against your rules, writing only to verified
                    addresses and keeping a never-contact list, but these checks don't replace your
                    own judgement or legal obligations.
                </P>
            </>
        ),
    },
    {
        id: "ai",
        title: "The assistant's work",
        body: (
            <P>
                Parley's plans, fit scores, drafts and summaries are produced with AI and can be
                wrong or incomplete. Fit scores are a way to prioritise outreach, not a hiring
                decision, and a person decides who is contacted and hired. Check anything before you
                rely on it.
            </P>
        ),
    },
    {
        id: "content",
        title: "Your content and data",
        body: (
            <>
                <P>
                    You own what you put into Parley, including your messages, files and candidate
                    lists. You give us permission to store, process and transmit it only as needed
                    to provide Parley to you, as described in the{" "}
                    <Link to="/privacy" className={link}>
                        Privacy Policy
                    </Link>
                    . We don't use your content or your Gmail data to train AI models.
                </P>
                <P>
                    You confirm you have the right to add the information you upload or import,
                    including information about candidates.
                </P>
            </>
        ),
    },
    {
        id: "third-party",
        title: "Third-party services",
        body: (
            <P>
                Parley works with services such as Gmail, LinkedIn and People Data Labs. Your use of
                them is governed by their own terms, and you're responsible for complying with them,
                including any limits on how their data can be used and on automated activity.
                LinkedIn and other services may limit or restrict accounts they believe break their
                rules. We aren't responsible for those services, for actions they take on your
                account or for changes to them that affect Parley.
            </P>
        ),
    },
    {
        id: "use",
        title: "Acceptable use",
        body: (
            <>
                <P>You agree not to:</P>
                <List
                    items={[
                        "break the law or anyone's rights through Parley;",
                        "send spam, harassing messages or misleading content;",
                        "try to get around Parley's limits, checks or security, or access another account's data;",
                        "copy, resell or reverse engineer Parley, or use it to build a competing product;",
                        "overload or interfere with the service, or access it with automated tools other than those we provide.",
                    ]}
                />
            </>
        ),
    },
    {
        id: "termination",
        title: "Suspension and termination",
        body: (
            <>
                <P>
                    You can stop using Parley and delete your account at any time. We may suspend or
                    close an account that breaks these terms, puts other people at risk or goes
                    unpaid, and we'll tell you why unless the law or safety prevents it.
                </P>
                <P>
                    When an account closes, its data is deleted as described in the Privacy Policy.
                    The sections on responsibilities, liability and governing law continue to apply.
                </P>
            </>
        ),
    },
    {
        id: "changes",
        title: "Changes to Parley and these terms",
        body: (
            <P>
                We improve Parley over time, which can mean changing or removing features. If we
                change these terms in a way that matters, we'll tell you by email at least 30 days
                before the change takes effect. Continuing to use Parley after that means you accept
                the new terms.
            </P>
        ),
    },
    {
        id: "warranty",
        title: "Disclaimer",
        body: (
            <P>
                Parley is provided "as is" and "as available". To the extent the law allows, we
                disclaim all warranties, express or implied, including warranties of
                merchantability, fitness for a particular purpose and non-infringement. We don't
                promise that Parley will be uninterrupted or error-free, or that it will produce any
                particular hiring result.
            </P>
        ),
    },
    {
        id: "liability",
        title: "Limitation of liability",
        body: (
            <>
                <P>
                    To the extent the law allows, we aren't liable for indirect, incidental,
                    special, consequential or punitive damages, or for lost profits, revenue, data
                    or goodwill, arising from your use of Parley.
                </P>
                <P>
                    Our total liability for any claim relating to Parley is limited to the amount
                    you paid us in the 12 months before the claim arose.
                </P>
            </>
        ),
    },
    {
        id: "indemnity",
        title: "Indemnity",
        body: (
            <P>
                You'll defend and compensate us for claims, losses and costs, including reasonable
                legal fees, that arise from the messages you send through Parley, the information
                you add to it or your breach of these terms.
            </P>
        ),
    },
    {
        id: "law",
        title: "Governing law",
        body: (
            <P>
                These terms are governed by the laws of {COMPANY.governingLaw}. Disputes go to the
                courts of British Columbia, in Vancouver, unless the law where you live gives you
                the right to bring them elsewhere.
            </P>
        ),
    },
    {
        id: "contact",
        title: "Contact",
        body: (
            <P>
                Questions about these terms go to <Mail to={SUPPORT_EMAIL} />, or by mail to{" "}
                {COMPANY.legalName}, {COMPANY.location}.
            </P>
        ),
    },
];

export function Terms() {
    return (
        <LegalPage
            title="Terms of Service"
            path="/terms"
            intro={
                <P>
                    Please read these terms before using Parley. They cover your trial and plan,
                    your responsibilities when you contact candidates, and what you can expect from
                    us.
                </P>
            }
            sections={SECTIONS}
        />
    );
}
