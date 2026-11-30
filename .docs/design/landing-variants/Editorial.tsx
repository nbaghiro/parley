/* Variation C, Editorial: warm paper, a left-aligned serif hero, the demo captioned like a figure
   and the steps as large numerals over thin rules. */

import type { CSSProperties } from "react";

import { CHAPTERS } from "@/screens/marketing/copy";
import { ProductDemo } from "@/screens/marketing/ProductDemo";
import { AUDIENCE, CONTROLS, LEDE, SOURCES } from "@/screens/marketing/copy";
import { Ctas, Footer, Header, NavLink } from "@/screens/marketing/shared";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";

const PAPER = {
  "--bg": "#fbfaf6",
  "--side": "#f3f1ea",
  "--line": "#e8e4d9",
  "--line2": "#dcd7ca",
} as CSSProperties;

export function Editorial() {
  return (
    <div style={PAPER} className="bg-bg">
      <Header
        nav={
          <>
            <NavLink href="#how">How it works</NavLink>
            <NavLink href="#control">What you control</NavLink>
          </>
        }
      />
      <main>
        <section className="mx-auto max-w-[1360px] px-4 pt-14 sm:px-6 sm:pt-20 lg:px-8">
          <div className="mb-10 flex items-center justify-between border-b border-line pb-4 font-mono text-[12px] text-mute">
            <span>Parley · Recruiting assistant</span>
            <span className="hidden sm:inline">{AUDIENCE}</span>
          </div>
          <div className="grid gap-10 lg:grid-cols-[minmax(0,7fr)_minmax(0,4fr)] lg:items-end lg:gap-20">
            <h1 className="m-0 font-prose text-[46px] leading-[1.0] font-normal tracking-[-0.03em] sm:text-[76px]">
              One conversation per role, from job description to first reply.
            </h1>
            <div className="lg:pb-4">
              <p className="m-0 mb-7 text-[17px] leading-[1.6] text-mute">{LEDE}</p>
              <Ctas align="start" />
            </div>
          </div>
        </section>

        <section aria-label="Product demo" className="mx-auto max-w-[1440px] px-3 pt-16 pb-6 sm:px-6 sm:pt-24 lg:px-8">
          <div data-theme="light">
            <ProductDemo frame="tray" chapters={false} />
          </div>
          <p className="mx-auto mt-4 mb-0 max-w-[1360px] px-1 font-mono text-[12px] text-mute">
            Fig. 1 · A search for a senior backend engineer, from the job description to the first intro.
          </p>
        </section>

        <section id="how" className="mx-auto max-w-[1360px] px-4 pt-20 pb-8 sm:px-6 md:pt-28 lg:px-8">
          <h2 className="m-0 mb-12 max-w-[720px] font-prose text-[34px] leading-[1.1] font-normal tracking-[-0.02em] sm:text-[48px]">
            How a search runs
          </h2>
          <ol className="m-0 grid list-none gap-10 p-0 md:grid-cols-3 md:gap-12">
            {CHAPTERS.map((c, i) => (
              <li key={c.label} className="border-t border-ink pt-5">
                <span className="mb-6 block font-prose text-[64px] leading-none font-light text-faint">{i + 1}</span>
                <h3 className="m-0 mb-2 text-[17px] font-semibold">{c.title}</h3>
                <p className="m-0 text-[15px] leading-[1.65] text-mute">{c.body}</p>
              </li>
            ))}
          </ol>
        </section>

        <section id="control" className="mx-auto max-w-[1360px] px-4 py-20 sm:px-6 md:py-28 lg:px-8">
          <div className="grid gap-10 md:grid-cols-[minmax(0,4fr)_minmax(0,7fr)] md:gap-20">
            <div>
              <h2 className="m-0 mb-4 font-prose text-[34px] leading-[1.1] font-normal tracking-[-0.02em] sm:text-[44px]">
                Parley does the legwork. Decisions stay with you.
              </h2>
              <p className="m-0 mb-8 text-[16px] leading-[1.6] text-mute">
                Your rules apply to every search. You can change them from the conversation or in Ground rules.
              </p>
              <p className="m-0 font-mono text-[12px] leading-[1.9] text-mute">
                Works with
                <br />
                {SOURCES.join(" · ")}
              </p>
            </div>
            <dl className="m-0">
              {CONTROLS.map((c, i) => (
                <div
                  key={c.title}
                  className={`grid gap-2 border-t border-line py-7 sm:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] sm:gap-8 ${i === CONTROLS.length - 1 ? "border-b" : ""}`}
                >
                  <dt className="font-prose text-[24px] leading-[1.2]">{c.title}</dt>
                  <dd className="m-0 text-[15px] leading-[1.65] text-mute">{c.body}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>

        <section className="border-t border-line bg-side">
          <div className="mx-auto max-w-[1360px] px-4 py-20 sm:px-6 md:py-28 lg:px-8">
            <h2 className="m-0 mb-4 max-w-[900px] font-prose text-[40px] leading-[1.04] font-normal tracking-[-0.025em] sm:text-[68px]">
              Start with one open role.
            </h2>
            <p className="m-0 mb-8 max-w-[520px] text-[17px] leading-[1.55] text-mute">
              Create an account, paste the job description and review the plan Parley writes for it.
            </p>
            <Link
              to="/signup"
              className="inline-flex items-center gap-2 border-b border-ink pb-1 text-[17px] font-medium"
            >
              Create an account
              <Icon name="arrowRight" size={16} />
            </Link>
          </div>
        </section>
      </main>
      <Footer />
    </div>
  );
}
