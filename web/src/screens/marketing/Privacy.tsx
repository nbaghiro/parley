/* The Privacy Policy, written from what Parley does. It includes the disclosure Google requires
   for apps that use restricted Gmail scopes. */

import { COMPANY, PRIVACY_EMAIL } from "@/lib/site";
import { Link } from "@/ui/Link";

import { B, LegalPage, List, Mail, P, type LegalSection } from "./LegalPage";

const GOOGLE_POLICY = "https://developers.google.com/terms/api-services-user-data-policy";

const SECTIONS: LegalSection[] = [
    {
        id: "who",
        title: "Who we are",
        body: (
            <>
                <P>
                    Parley is a recruiting assistant operated by {COMPANY.legalName} ("we", "us"),
                    based in {COMPANY.location}. This policy explains what information Parley
                    collects, how we use it and the choices you have.
                </P>
                <P>
                    It covers two groups of people: <B>users</B>, the recruiters and hiring managers
                    who use Parley, and <B>candidates</B>, the people a user adds to a search or
                    contacts through Parley. Users decide whose details to add and whom to contact.
                    We process candidate information to provide Parley to them.
                </P>
            </>
        ),
    },
    {
        id: "collect",
        title: "Information we collect",
        body: (
            <>
                <P>
                    <B>Account information.</B> Your name and email address, and if you sign in with
                    Google, the basic profile details Google shares (name, email address and profile
                    picture).
                </P>
                <P>
                    <B>Gmail information.</B> When you connect Gmail, we store an encrypted grant
                    that lets Parley send email as you and read your mail. We keep the messages
                    Parley sends, and the replies, bounce reports and opt-outs that arrive on those
                    email threads. Parley skips all other mail and doesn't store it.
                </P>
                <P>
                    <B>LinkedIn information.</B> Parley doesn't connect to your LinkedIn account. It
                    keeps the LinkedIn notes and InMails it drafts for you to send yourself, and the
                    replies you paste in. It never has your LinkedIn password.
                </P>
                <P>
                    <B>What you give Parley.</B> Your messages to the assistant, job descriptions
                    and other files you upload, search plans, rules such as your daily limit and
                    quiet hours, and the name and postal address in your email footer.
                </P>
                <P>
                    <B>Candidate information.</B> Names, job titles, employers, work history,
                    locations, profile links and work email addresses, along with fit scores and the
                    messages exchanged with them. This comes from files and text users import, from
                    People Data Labs when Parley searches for a user, and from our email finding and
                    verification providers. Parley records where each candidate came from.
                </P>
                <P>
                    <B>Billing information.</B> When you choose a plan, we keep your plan, when it
                    renews or ends, and the ID Stripe gives your billing account. Our payment
                    processor, Stripe, collects and holds your card details and keeps your invoices
                    and receipts; we don't store card numbers. We give Stripe your name and email
                    address so it can send your receipts.
                </P>
                <P>
                    <B>Technical information.</B> Logs of activity in your account, your IP address,
                    browser type and error reports, which we use to run and secure Parley.
                </P>
            </>
        ),
    },
    {
        id: "use",
        title: "How we use information",
        body: (
            <>
                <List
                    items={[
                        "To provide Parley: planning searches, finding and scoring candidates, drafting messages, sending the emails you approve and reading the replies.",
                        "To keep Parley secure, prevent abuse and enforce our Terms.",
                        "To answer your questions and give you support.",
                        "To send you service messages, such as sign-in codes, trial and billing notices, and changes to these policies.",
                        "To meet legal obligations, such as honouring opt-outs and responding to lawful requests.",
                    ]}
                />
                <P>
                    We don't sell personal information, and we don't use it for advertising. We
                    don't use your Gmail data or candidate information to train AI models.
                </P>
            </>
        ),
    },
    {
        id: "google",
        title: "Google user data",
        body: (
            <>
                <P>
                    Parley asks for permission to send email from your Gmail account and to read
                    your Gmail messages. It uses these permissions only to send the messages you
                    approve (or the follow-ups you've told a search to send on schedule) and to find
                    replies, bounces and opt-outs on threads Parley started, so it can show them to
                    you, stop follow-ups and keep your never-contact list current.
                </P>
                <P>
                    Parley's use and transfer of information received from Google APIs to any other
                    app will adhere to the{" "}
                    <a
                        href={GOOGLE_POLICY}
                        className="font-medium text-ink underline decoration-line2 underline-offset-[3px]"
                    >
                        Google API Services User Data Policy
                    </a>
                    , including the Limited Use requirements. In particular, we don't use Gmail data
                    for advertising, don't sell it, don't use it to train generalised AI or machine
                    learning models, and don't allow people to read it except with your permission,
                    for security, to comply with the law, or when it has been made unidentifiable.
                </P>
                <P>
                    Parley's assistant reads replies on Parley's threads to sort them and draft
                    answers. This runs through Anthropic's API, which doesn't use the data to train
                    its models.
                </P>
            </>
        ),
    },
    {
        id: "providers",
        title: "Service providers",
        body: (
            <>
                <P>
                    We use these providers to run Parley. Each receives only what it needs for its
                    part of the service.
                </P>
                <List
                    items={[
                        <>
                            <B>Neon</B>: database and sign-in
                        </>,
                        <>
                            <B>Render</B>: application hosting
                        </>,
                        <>
                            <B>Temporal</B>: running Parley's background work, such as scheduled
                            follow-ups
                        </>,
                        <>
                            <B>Cloudflare</B>: storage for uploaded files
                        </>,
                        <>
                            <B>Anthropic</B>: the AI models behind Parley's assistant
                        </>,
                        <>
                            <B>Google</B>: Gmail sending and reading, and Google sign-in
                        </>,
                        <>
                            <B>Findymail</B>: finding work email addresses
                        </>,
                        <>
                            <B>MillionVerifier</B>: checking email addresses before sending
                        </>,
                        <>
                            <B>People Data Labs</B>: candidate searches
                        </>,
                        <>
                            <B>Stripe</B>: billing and payments
                        </>,
                        <>
                            <B>Sentry</B>: error monitoring
                        </>,
                        "An email delivery provider, for sign-in and password reset emails",
                    ]}
                />
                <P>
                    These providers may process information in the United States and Canada. Where
                    information about people in Canada is processed in another country, it may be
                    accessible to that country's authorities under its laws.
                </P>
            </>
        ),
    },
    {
        id: "sharing",
        title: "When we share information",
        body: (
            <List
                items={[
                    "With the service providers above, to run Parley.",
                    "When you direct us to, for example by sending a message to a candidate.",
                    "When the law requires it, or to protect the rights, safety or property of our users, candidates or the public.",
                    "As part of a merger, acquisition or sale of assets, in which case this policy continues to apply to the information transferred.",
                ]}
            />
        ),
    },
    {
        id: "retention",
        title: "How long we keep information",
        body: (
            <>
                <P>
                    We keep your account's information while your account is open. When an account
                    is deleted, its searches, candidates, messages, activity log, connections,
                    never-contact list and uploaded files are deleted with it, within 30 days.
                    Copies in our backups are removed as those backups expire.
                </P>
                <P>
                    We may keep limited records longer where the law requires, such as billing
                    records for tax purposes.
                </P>
            </>
        ),
    },
    {
        id: "rights",
        title: "Your choices and rights",
        body: (
            <>
                <P>
                    Depending on where you live, including under Canada's PIPEDA, British Columbia's
                    PIPA and the California Consumer Privacy Act, you may have the right to access
                    the personal information we hold about you, correct it, delete it, get a copy of
                    it or object to how it's used.
                </P>
                <P>
                    You can change most of your information in Settings and disconnect Gmail at any
                    time. To delete your account, use Delete account at the foot of Settings. For
                    any other request, or if you can't sign in, write to <Mail to={PRIVACY_EMAIL} />{" "}
                    from the address on your account. We respond within 30 days. We won't treat you
                    differently for exercising these rights.
                </P>
            </>
        ),
    },
    {
        id: "candidates",
        title: "If you were contacted through Parley",
        body: (
            <>
                <P>
                    A recruiter or hiring manager using Parley added your professional details to a
                    search, from a source such as a LinkedIn export, a professional data provider or
                    your public profile, and decided to contact you about a role. Their email or
                    LinkedIn message came from their own account.
                </P>
                <P>
                    Every email sent through Parley has an unsubscribe link. Using it, or replying
                    to the email to ask not to be contacted, stops all further messages from that
                    recruiter through Parley. To ask what information we hold about you or to have
                    it deleted, write to <Mail to={PRIVACY_EMAIL} />. You can also contact the
                    recruiter directly.
                </P>
            </>
        ),
    },
    {
        id: "security",
        title: "Security",
        body: (
            <P>
                We encrypt Gmail grants before storing them, limit every query to the account it
                belongs to, and use encrypted connections throughout. No system is perfectly secure,
                so we can't guarantee that information will never be accessed without permission.
                The{" "}
                <Link
                    to="/security"
                    className="font-medium text-ink underline decoration-line2 underline-offset-[3px]"
                >
                    security page
                </Link>{" "}
                has more detail.
            </P>
        ),
    },
    {
        id: "children",
        title: "Children",
        body: (
            <P>
                Parley is for professional use and isn't directed to anyone under 18. We don't
                knowingly collect their information.
            </P>
        ),
    },
    {
        id: "changes",
        title: "Changes to this policy",
        body: (
            <P>
                If we change this policy, we'll update the date at the top. For significant changes,
                we'll tell users by email before they take effect.
            </P>
        ),
    },
    {
        id: "contact",
        title: "Contact",
        body: (
            <P>
                Questions about this policy or your information go to <Mail to={PRIVACY_EMAIL} />,
                or by mail to {COMPANY.legalName}, {COMPANY.location}.
            </P>
        ),
    },
];

export function Privacy() {
    return (
        <LegalPage
            title="Privacy Policy"
            path="/privacy"
            intro={
                <P>
                    This policy describes how {COMPANY.legalName} handles personal information in
                    Parley, for the people who use it and the candidates they contact.
                </P>
            }
            sections={SECTIONS}
        />
    );
}
