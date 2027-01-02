/* Contact: where to write for help, privacy requests and everything else. */

import { COMPANY, PRIVACY_EMAIL, SUPPORT_EMAIL } from "@/lib/site";
import { Icon, type IconName } from "@/ui/Icon";
import { Link } from "@/ui/Link";

import { PageHead, SiteLayout } from "./SiteLayout";

const CHANNELS: { icon: IconName; title: string; body: string; email: string }[] = [
    {
        icon: "message",
        title: "Help and questions",
        body: "Questions about Parley, your account, billing or a plan for a team.",
        email: SUPPORT_EMAIL,
    },
    {
        icon: "shield",
        title: "Privacy and security",
        body: "A candidate asking about their data, a security issue to report, or deleting an account you can't sign in to. You can delete your own account in Settings.",
        email: PRIVACY_EMAIL,
    },
];

export function Contact() {
    return (
        <SiteLayout title="Contact" path="/contact">
            <PageHead
                eyebrow="Contact"
                title="Get in touch"
                lede="Write to us and a person will reply. If you're signed in, use the address on your account so we can find it."
            />
            <section className="mx-auto max-w-[920px] px-4 pb-24 sm:px-6">
                <div className="grid gap-4 md:grid-cols-2">
                    {CHANNELS.map((c) => (
                        <div
                            key={c.title}
                            className="flex flex-col rounded-[20px] border border-line bg-card p-7 sm:p-8"
                        >
                            <span className="mb-6 grid size-11 place-items-center rounded-[12px] border border-line bg-side">
                                <Icon name={c.icon} size={19} />
                            </span>
                            <h2 className="m-0 mb-2 text-[18px] font-semibold">{c.title}</h2>
                            <p className="m-0 mb-6 text-[15px] leading-[1.6] text-mute">{c.body}</p>
                            <a
                                href={`mailto:${c.email}`}
                                className="mt-auto inline-flex items-center gap-2 text-[15px] font-medium text-ink underline decoration-line2 underline-offset-[3px] hover:decoration-ink"
                            >
                                {c.email}
                                <Icon name="arrowRight" size={15} />
                            </a>
                        </div>
                    ))}
                </div>
                <div className="mt-4 rounded-[20px] border border-line bg-side p-7 sm:p-8">
                    <h2 className="m-0 mb-2 text-[16px] font-semibold">
                        Contacted by someone using Parley?
                    </h2>
                    <p className="m-0 text-[15px] leading-[1.6] text-mute">
                        Use the unsubscribe link in the email, or reply asking not to be contacted,
                        and you won't hear from that recruiter through Parley again. The{" "}
                        <Link
                            to="/privacy#candidates"
                            className="font-medium text-ink underline decoration-line2 underline-offset-[3px]"
                        >
                            Privacy Policy
                        </Link>{" "}
                        explains where your details came from and how to have them removed.
                    </p>
                </div>
                <p className="mt-10 mb-0 text-center text-[14px] text-faint">
                    {COMPANY.legalName} · {COMPANY.location}
                </p>
            </section>
        </SiteLayout>
    );
}
