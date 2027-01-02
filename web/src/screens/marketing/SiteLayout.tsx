/* The frame for the public pages: header, footer and the page title. It stays in the light theme
   whatever the visitor's system prefers. A signed-in visitor gets "Open Parley" in place of the
   sign-in links, which takes them back to the app; the app's logo brings them here. */

import { useEffect, type ReactNode } from "react";

import { COMPANY, PLAN } from "@/lib/site";
import { useSession } from "@/lib/session";
import { Link } from "@/ui/Link";
import { MarkTile } from "@/ui/Mark";

const NAV = [
    { to: "/how-it-works", label: "How it works" },
    { to: "/pricing", label: "Pricing" },
    { to: "/security", label: "Security" },
];

const FOOTER = [
    {
        title: "Product",
        links: [
            { to: "/how-it-works", label: "How it works" },
            { to: "/pricing", label: "Pricing" },
            { to: "/security", label: "Security and data" },
        ],
    },
    {
        title: "Company",
        links: [
            { to: "/contact", label: "Contact" },
            { to: "/privacy", label: "Privacy Policy" },
            { to: "/terms", label: "Terms of Service" },
        ],
    },
];

/** The site's two button styles, for links that act as buttons. */
export const PRIMARY =
    "inline-flex min-h-11 items-center justify-center gap-2 rounded-[10px] border border-pri bg-pri px-[18px] text-[15px] font-medium text-pri-ink hover:opacity-[.88]";
const SECONDARY =
    "inline-flex min-h-11 items-center justify-center rounded-[10px] border border-line2 bg-card px-[18px] text-[15px] font-medium text-ink hover:border-faint";

function Header({ current }: { current?: string }) {
    const { status } = useSession();
    return (
        <header className="mx-head">
            {/* Signed in, "/" is Today, so the site's own home is /home. */}
            <Link
                className="mx-brand"
                to={status === "authed" ? "/home" : "/"}
                aria-label="Parley home"
            >
                <MarkTile size={36} markSize={22} />
                <span className="mx-brand-name">Parley</span>
            </Link>
            <nav className="mx-nav" aria-label="Main">
                {NAV.map((n) => (
                    <Link key={n.to} to={n.to} aria-current={current === n.to ? "page" : undefined}>
                        {n.label}
                    </Link>
                ))}
            </nav>
            <span className="mx-grow" />
            <div className="mx-head-actions">
                {status === "authed" ? (
                    <Link className="mx-btn dark" to="/">
                        Open Parley
                    </Link>
                ) : (
                    <>
                        <Link className="mx-btn ghost" to="/signin">
                            Sign in
                        </Link>
                        <Link className="mx-btn dark" to="/signup">
                            Start your {PLAN.trialDays}-day trial
                        </Link>
                    </>
                )}
            </div>
        </header>
    );
}

function Footer() {
    return (
        <footer className="mx-foot">
            <div className="mx-foot-cols">
                <div>
                    <div className="mx-brand" style={{ fontSize: 16, color: "var(--ink)" }}>
                        <MarkTile size={22} markSize={13} />
                        Parley
                    </div>
                    <p style={{ margin: "14px 0 0", maxWidth: 340 }}>
                        A recruiting assistant for recruiters and hiring managers.
                    </p>
                </div>
                {FOOTER.map((col) => (
                    <nav key={col.title} aria-label={col.title}>
                        <p className="mx-foot-h">{col.title}</p>
                        <ul>
                            {col.links.map((l) => (
                                <li key={l.to}>
                                    <Link to={l.to}>{l.label}</Link>
                                </li>
                            ))}
                        </ul>
                    </nav>
                ))}
            </div>
            <div className="mx-foot-base">
                <span>
                    © {new Date().getFullYear()} {COMPANY.legalName}
                </span>
                <span>{COMPANY.location}</span>
                <span className="mx-grow" />
                <span>People and companies shown are samples.</span>
            </div>
        </footer>
    );
}

export function SiteLayout({
    title,
    path,
    children,
}: {
    title?: string;
    path?: string;
    children: ReactNode;
}) {
    useEffect(() => {
        document.title = title
            ? `${title} · Parley`
            : "Parley · Agentic recruiting, under your rules";
    }, [title]);

    return (
        <div className="mx-page" data-theme="light">
            <div className="mx-wrap">
                <Header current={path} />
            </div>
            <main>{children}</main>
            <div className="mx-wrap">
                <Footer />
            </div>
        </div>
    );
}

/* The closing call to action the inner pages end with. */
export function StartBand() {
    return (
        <section className="px-3 pb-3 sm:px-6 sm:pb-6 lg:px-8">
            <div className="mx-auto max-w-[1424px] rounded-[28px] bg-side px-4 py-20 text-center sm:px-6 md:py-24">
                <h2 className="m-0 mb-3.5 font-prose text-[36px] leading-[1.08] font-normal tracking-[-0.02em] sm:text-[52px]">
                    Start with one open role
                </h2>
                <p className="mx-auto mb-8 max-w-[540px] text-[17px] leading-[1.55] text-mute">
                    Create an account and tell Parley about the role. Your {PLAN.trialDays}-day
                    trial starts when you sign up.
                </p>
                <div className="flex flex-wrap justify-center gap-2.5">
                    <Link to="/signup" className={PRIMARY}>
                        Start your {PLAN.trialDays}-day trial
                    </Link>
                    <Link to="/pricing" className={SECONDARY}>
                        See pricing
                    </Link>
                </div>
            </div>
        </section>
    );
}

/* A page heading for the inner pages. */
export function PageHead({
    eyebrow,
    title,
    lede,
}: {
    eyebrow: string;
    title: string;
    lede?: ReactNode;
}) {
    return (
        <section className="mx-auto max-w-[1180px] px-4 pt-16 pb-12 text-center sm:px-6 sm:pt-24 sm:pb-16">
            <p className="m-0 mb-4 text-[13px] font-medium text-mute">{eyebrow}</p>
            <h1 className="mx-auto mb-5 max-w-[860px] font-prose text-[40px] leading-[1.06] font-normal tracking-[-0.025em] text-balance sm:text-[60px]">
                {title}
            </h1>
            {lede ? (
                <p className="mx-auto m-0 max-w-[640px] text-[17px] leading-[1.6] text-balance text-mute sm:text-[18px]">
                    {lede}
                </p>
            ) : null}
        </section>
    );
}
