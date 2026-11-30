/* Variation B, Ink: a light hero, then the demo sinks into a deep ink band that carries the steps
   and the controls in the dark theme. The demo itself stays light. */

import { CHAPTERS } from "@/screens/marketing/copy";
import { ProductDemo } from "@/screens/marketing/ProductDemo";
import { AUDIENCE, CONTROLS, LEDE, PRIMARY, SOURCES } from "@/screens/marketing/copy";
import { Ctas, Footer, Header, NavLink } from "@/screens/marketing/shared";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";

const INK = "#121211";

export function Ink() {
  return (
    <>
      <Header
        bordered={false}
        nav={
          <>
            <NavLink href="#how">How it works</NavLink>
            <NavLink href="#control">What you control</NavLink>
          </>
        }
      />
      <main>
        <section className="mx-auto grid max-w-[1360px] gap-8 px-4 pt-14 sm:px-6 sm:pt-20 lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)] lg:items-end lg:gap-16 lg:px-8">
          <div>
            <p className="m-0 mb-5 font-mono text-[12.5px] tracking-[0.02em] text-mute">{AUDIENCE}</p>
            <h1 className="m-0 font-prose text-[44px] leading-[1.02] font-normal tracking-[-0.03em] sm:text-[80px]">
              A recruiting assistant you approve at every step.
            </h1>
          </div>
          <div className="lg:pb-3">
            <p className="m-0 mb-7 max-w-[460px] text-[17px] leading-[1.6] text-mute sm:text-[18px]">{LEDE}</p>
            <Ctas align="start" />
          </div>
        </section>

        <section
          id="how"
          aria-label="Product demo"
          className="relative mt-14 sm:mt-20"
          style={{
            background: `linear-gradient(to bottom, var(--bg) 0, var(--bg) 34%, ${INK} 34%)`,
          }}
        >
          <div className="mx-auto max-w-[1440px] px-3 sm:px-6 lg:px-8">
            <div className="relative">
              <div
                aria-hidden="true"
                className="pointer-events-none absolute inset-x-[10%] top-[30%] bottom-[-6%] rounded-full opacity-70 blur-[90px]"
                style={{
                  background: "radial-gradient(closest-side, rgba(150,170,200,.35), transparent)",
                }}
              />
              <div data-theme="light" className="relative">
                <ProductDemo frame="bare" chapters={false} />
              </div>
            </div>
          </div>

          <div data-theme="dark" style={{ background: INK }} className="text-ink">
            <ol className="m-0 mx-auto grid max-w-[1360px] list-none gap-10 px-4 pt-16 pb-6 sm:px-6 md:grid-cols-3 md:gap-12 md:pt-20 lg:px-8">
              {CHAPTERS.map((c) => (
                <li key={c.label} className="border-t border-line2 pt-6">
                  <p className="m-0 mb-3 font-mono text-[12px] text-faint">{c.label}</p>
                  <h3 className="m-0 mb-2 font-prose text-[24px] leading-[1.2] font-normal">{c.title}</h3>
                  <p className="m-0 text-[15px] leading-[1.6] text-mute">{c.body}</p>
                </li>
              ))}
            </ol>

            <div id="control" className="mx-auto max-w-[1360px] px-4 pt-20 pb-24 sm:px-6 md:pt-28 md:pb-32 lg:px-8">
              <div className="mb-12 grid gap-6 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] md:items-end">
                <h2 className="m-0 font-prose text-[36px] leading-[1.08] font-normal tracking-[-0.02em] sm:text-[52px]">
                  Parley does the legwork. Decisions stay with you.
                </h2>
                <p className="m-0 max-w-[460px] text-[16px] leading-[1.6] text-mute md:justify-self-end">
                  Your rules apply to every search. You can change them from the conversation or in Ground rules.
                </p>
              </div>
              <div className="grid gap-px overflow-hidden rounded-[20px] border border-line2 bg-line2 sm:grid-cols-2 lg:grid-cols-4">
                {CONTROLS.map((c) => (
                  <div key={c.title} className="p-7" style={{ background: INK }}>
                    <span className="mb-8 grid size-10 place-items-center rounded-full border border-line2 text-ink">
                      <Icon name={c.icon} size={17} />
                    </span>
                    <h3 className="m-0 mb-2 text-[16px] font-semibold">{c.title}</h3>
                    <p className="m-0 text-[14.5px] leading-[1.6] text-mute">{c.body}</p>
                  </div>
                ))}
              </div>
              <p className="mt-10 mb-0 text-[14px] leading-[1.7] text-faint">
                Works with {SOURCES.slice(0, -1).join(", ")} and {SOURCES[SOURCES.length - 1]}.
              </p>
            </div>
          </div>
        </section>

        <section className="mx-auto max-w-[1360px] px-4 py-20 sm:px-6 md:py-28 lg:px-8">
          <div className="flex flex-col items-start justify-between gap-8 md:flex-row md:items-end">
            <div>
              <h2 className="m-0 mb-3 font-prose text-[38px] leading-[1.06] font-normal tracking-[-0.02em] sm:text-[56px]">
                Start with one open role
              </h2>
              <p className="m-0 max-w-[520px] text-[17px] leading-[1.55] text-mute">
                Create an account, paste the job description and review the plan Parley writes for it.
              </p>
            </div>
            <Link to="/signup" className={PRIMARY}>
              Create an account
              <Icon name="arrowRight" size={16} />
            </Link>
          </div>
        </section>
      </main>
      <Footer />
    </>
  );
}
