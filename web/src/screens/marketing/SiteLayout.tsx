/* The frame for the public pages: header, footer and the page title. It stays in the light theme
   whatever the visitor's system prefers. A signed-in visitor gets "Open Parley" in place of the
   sign-in links. */

import { useEffect, type ReactNode } from "react";

import { PRIMARY, SECONDARY } from "@/screens/marketing/copy";
import { COMPANY, PLAN } from "@/lib/site";
import { useSession } from "@/lib/session";
import { Link } from "@/ui/Link";
import { MarkTile } from "@/ui/Mark";

const NAV = [
  { to: "/how-it-works", label: "How it works" },
  { to: "/pricing", label: "Pricing" },
  { to: "/security", label: "Security" },
];

function Brand() {
  return (
    <Link to="/" aria-label="Parley home" className="flex items-center gap-[9px] rounded-lg">
      <MarkTile />
      <b className="text-base font-semibold tracking-[-0.01em]">Parley</b>
    </Link>
  );
}

function Header({ current }: { current?: string }) {
  const { status } = useSession();
  return (
    <header className="border-b border-line">
      <div className="mx-auto flex h-16 max-w-[1360px] items-center gap-8 px-4 sm:px-6 lg:px-8">
        <Brand />
        <nav aria-label="Main" className="hidden gap-6 text-[14px] md:flex">
          {NAV.map((n) => (
            <Link
              key={n.to}
              to={n.to}
              aria-current={current === n.to ? "page" : undefined}
              className={current === n.to ? "font-medium text-ink" : "text-mute hover:text-ink"}
            >
              {n.label}
            </Link>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-1.5 sm:gap-2">
          {status === "authed" ? (
            <Link
              to="/"
              className="inline-flex min-h-9 items-center rounded-lg border border-pri bg-pri px-3.5 text-[14px] font-medium text-pri-ink hover:opacity-[.88]"
            >
              Open Parley
            </Link>
          ) : (
            <>
              <Link to="/signin" className="rounded-lg px-3 py-2.5 text-[14px] font-medium hover:bg-soft2">
                Sign in
              </Link>
              <Link
                to="/signup"
                className="inline-flex min-h-9 items-center rounded-lg border border-pri bg-pri px-3.5 text-[14px] font-medium text-pri-ink hover:opacity-[.88]"
              >
                Create an account
              </Link>
            </>
          )}
        </div>
      </div>
    </header>
  );
}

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

function Footer() {
  return (
    <footer className="border-t border-line">
      <div className="mx-auto grid max-w-[1360px] gap-10 px-4 py-14 sm:px-6 md:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1fr)] lg:px-8">
        <div>
          <div className="mb-4 flex items-center gap-[9px]">
            <MarkTile size={22} markSize={13} />
            <b className="text-[15px] font-semibold">Parley</b>
          </div>
          <p className="m-0 max-w-[340px] text-[14px] leading-[1.6] text-mute">
            A recruiting assistant for recruiters and hiring managers.
          </p>
        </div>
        {FOOTER.map((col) => (
          <nav key={col.title} aria-label={col.title}>
            <p className="m-0 mb-3 text-[13px] font-medium text-faint">{col.title}</p>
            <ul className="m-0 flex list-none flex-col gap-2.5 p-0 text-[14px]">
              {col.links.map((l) => (
                <li key={l.to}>
                  <Link to={l.to} className="text-mute hover:text-ink">
                    {l.label}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        ))}
      </div>
      <div className="border-t border-line">
        <div className="mx-auto flex max-w-[1360px] flex-wrap gap-x-6 gap-y-2 px-4 py-6 text-[13px] text-faint sm:px-6 lg:px-8">
          <span>
            © {new Date().getFullYear()} {COMPANY.legalName}
          </span>
          <span>{COMPANY.location}</span>
        </div>
      </div>
    </footer>
  );
}

export function SiteLayout({ title, path, children }: { title?: string; path?: string; children: ReactNode }) {
  useEffect(() => {
    document.title = title ? `${title} · Parley` : "Parley · A recruiting assistant you approve at every step";
  }, [title]);

  return (
    <div data-theme="light" className="min-h-full overflow-auto bg-bg font-ui text-ink">
      <Header current={path} />
      <main>{children}</main>
      <Footer />
    </div>
  );
}

/* The closing band most pages end with. */
/* The closing call to action. The home page passes withPrice, since it has no pricing section of
   its own; the other pages link to the pricing page. */
export function StartBand({
  title = "Start with one open role",
  withPrice = false,
}: {
  title?: string;
  withPrice?: boolean;
}) {
  return (
    <section className="px-3 pb-3 sm:px-6 sm:pb-6 lg:px-8">
      <div className="mx-auto max-w-[1424px] rounded-[28px] bg-side px-4 py-20 text-center sm:px-6 md:py-24">
        <h2 className="m-0 mb-3.5 font-prose text-[36px] leading-[1.08] font-normal tracking-[-0.02em] sm:text-[52px]">
          {title}
        </h2>
        <p className="mx-auto mb-8 max-w-[540px] text-[17px] leading-[1.55] text-mute">
          {withPrice
            ? `Create an account and tell Parley about the role. After your ${PLAN.trialDays}-day trial it's $${PLAN.monthly} per recruiter per month, or $${PLAN.annual} a year.`
            : `Create an account and tell Parley about the role. Your ${PLAN.trialDays}-day trial starts when you sign up.`}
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
export function PageHead({ eyebrow, title, lede }: { eyebrow: string; title: string; lede?: ReactNode }) {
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
