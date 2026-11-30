/* Variation D, Aurora: a soft wash of muted colour behind the hero, the demo in a frosted frame
   with two cards lifted off it, and the controls as a bento grid of small product moments. */

import type { ReactNode } from "react";

import { ProductDemo } from "@/screens/marketing/ProductDemo";
import { AUDIENCE, CONTROLS, LEDE, SOURCES } from "@/screens/marketing/copy";
import { Ctas, Footer, Header, NavLink } from "@/screens/marketing/shared";
import { Avatar } from "@/ui/Avatar";
import { FitScore } from "@/ui/FitScore";
import { Icon } from "@/ui/Icon";

function Wash({ className = "" }: { className?: string }) {
  return (
    <div aria-hidden="true" className={`pointer-events-none absolute inset-0 overflow-hidden ${className}`}>
      <div className="absolute top-[-12%] left-[8%] h-[520px] w-[620px] rounded-full bg-[#dfe8df] opacity-80 blur-[110px]" />
      <div className="absolute top-[4%] right-[4%] h-[480px] w-[560px] rounded-full bg-[#f3e6cc] opacity-80 blur-[110px]" />
      <div className="absolute top-[34%] left-[34%] h-[440px] w-[520px] rounded-full bg-[#e2e0f2] opacity-70 blur-[120px]" />
    </div>
  );
}

function Tile({
  title,
  body,
  children,
  className = "",
}: {
  title: string;
  body: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={`flex flex-col overflow-hidden rounded-[22px] border border-line bg-card ${className}`}>
      <div aria-hidden="true" className="flex min-h-[150px] flex-1 items-center justify-center bg-side/70 p-6">
        {children}
      </div>
      <div className="border-t border-line p-6">
        <h3 className="m-0 mb-1.5 text-[16px] font-semibold">{title}</h3>
        <p className="m-0 text-[14.5px] leading-[1.6] text-mute">{body}</p>
      </div>
    </div>
  );
}

const chip =
  "inline-flex items-center gap-1.5 rounded-[8px] border border-line2 bg-card px-2.5 py-1 text-[12.5px] text-mute";

export function Aurora() {
  const [approval, mailbox, sources, handoff] = CONTROLS;
  return (
    <>
      <div className="relative">
        <Wash />
        <div className="relative">
          <Header
            bordered={false}
            nav={
              <>
                <NavLink href="#how">How it works</NavLink>
                <NavLink href="#control">What you control</NavLink>
              </>
            }
          />
          <section className="mx-auto max-w-[1180px] px-4 pt-16 text-center sm:px-6 sm:pt-24">
            <p className="mx-auto mb-6 inline-flex items-center gap-2 rounded-full border border-white/80 bg-white/60 px-3 py-1 text-[13px] text-mute backdrop-blur">
              <Icon name="sparkle" size={13} />
              {AUDIENCE}
            </p>
            <h1 className="mx-auto mb-5 max-w-[900px] font-prose text-[42px] leading-[1.04] font-normal tracking-[-0.025em] sm:text-[72px]">
              Sourcing and outreach that waits for your approval.
            </h1>
            <p className="mx-auto mb-8 max-w-[600px] text-[17px] leading-[1.55] text-mute sm:text-[18px]">{LEDE}</p>
            <Ctas />
          </section>

          <section
            id="how"
            aria-label="Product demo"
            className="relative mx-auto max-w-[1440px] px-3 pt-14 pb-20 sm:px-6 sm:pt-20 lg:px-10"
          >
            <div className="relative rounded-[26px] border border-white/80 bg-white/45 p-2 shadow-[0_40px_120px_-60px_rgba(40,40,60,.45)] backdrop-blur-xl sm:p-3.5">
              <ProductDemo frame="bare" chapters={false} />
              <div
                aria-hidden="true"
                className="absolute -top-7 right-[9%] hidden w-[290px] items-center gap-3 rounded-[14px] border border-hl-line bg-hl px-4 py-3 shadow-[var(--pop)] xl:flex"
              >
                <b className="text-[12.5px] font-semibold text-hl-ink">Needs you</b>
                <span className="min-w-0 flex-1 truncate text-[13px] text-hl-ink">Maya's intro is ready.</span>
              </div>
              <div
                aria-hidden="true"
                className="absolute -bottom-8 -left-5 hidden w-[300px] grid-cols-[30px_minmax(0,1fr)_auto] items-center gap-3 rounded-[14px] border border-line bg-card px-3.5 py-3 shadow-[var(--pop)] xl:grid"
              >
                <Avatar name="Maya Okafor" />
                <span className="min-w-0">
                  <b className="block text-[13px] font-medium">Maya Okafor</b>
                  <small className="block truncate text-[12px] text-mute">Payments, 9 yrs</small>
                </span>
                <FitScore score={92} />
              </div>
            </div>
          </section>
        </div>
      </div>

      <main>
        <section id="control" className="mx-auto max-w-[1280px] px-4 pb-20 sm:px-6 md:pb-28 lg:px-8">
          <div className="mx-auto mb-12 max-w-[640px] text-center">
            <h2 className="m-0 mb-4 font-prose text-[34px] leading-[1.1] font-normal tracking-[-0.02em] sm:text-[46px]">
              Parley does the legwork. Decisions stay with you.
            </h2>
            <p className="m-0 text-[16px] leading-[1.6] text-mute">
              Your rules apply to every search. You can change them from the conversation or in Ground rules.
            </p>
          </div>
          <div className="grid gap-4 md:grid-cols-6">
            <Tile title={approval!.title} body={approval!.body} className="md:col-span-4">
              <div className="w-full max-w-[420px] rounded-[12px] border border-line bg-card shadow-[var(--comp)]">
                <div className="flex items-center gap-2 border-b border-hl-line bg-hl px-3.5 py-2.5 text-[12.5px] text-mute">
                  <Icon name="mail" size={14} />
                  <b className="font-semibold text-ink">Intro email to Maya Okafor</b>
                </div>
                <div className="flex items-center justify-end gap-2 px-3.5 py-2.5">
                  <span className="mr-auto text-[12px] text-mute">Nothing sends until you approve it.</span>
                  <span className="inline-flex items-center gap-1.5 rounded-[7px] bg-pri px-2.5 py-1 text-[12px] font-medium text-pri-ink">
                    <Icon name="check" size={12} />
                    Approve and send
                  </span>
                </div>
              </div>
            </Tile>
            <Tile title={mailbox!.title} body={mailbox!.body} className="md:col-span-2">
              <div className="flex flex-col items-center gap-2">
                <span className={chip}>
                  <Icon name="mail" size={13} />
                  avery@northwind.example
                </span>
                <span className={chip}>
                  <Icon name="clock" size={13} />
                  Quiet 7 PM to 8 AM
                </span>
                <span className={chip}>
                  <Icon name="send" size={13} />
                  40 a day
                </span>
              </div>
            </Tile>
            <Tile title={sources!.title} body={sources!.body} className="md:col-span-2">
              <div className="flex flex-wrap justify-center gap-2">
                {["People Data Labs", "Recruiter CSV", "Profile PDF"].map((s) => (
                  <span key={s} className={chip}>
                    <Icon name="layers" size={13} />
                    {s}
                  </span>
                ))}
              </div>
            </Tile>
            <Tile title={handoff!.title} body={handoff!.body} className="md:col-span-4">
              <div className="w-full max-w-[420px] rounded-[12px] border border-line bg-card px-4 py-3 shadow-[var(--comp)]">
                <div className="mb-1.5 flex items-center gap-2 text-[12.5px] text-mute">
                  <Avatar name="Hannah Lee" size="sm" />
                  <b className="font-medium text-ink">Hannah Lee replied</b>
                  <span className="ml-auto rounded-md bg-soft2 px-1.5 text-[11.5px]">Question</span>
                </div>
                <p className="m-0 mb-2 font-prose text-[14.5px]">What's the salary range for this one?</p>
                <span className="inline-flex items-center gap-1.5 text-[12px] text-hl-ink">
                  <Icon name="handoff" size={13} />
                  Handed to you. Follow-ups are paused.
                </span>
              </div>
            </Tile>
          </div>
          <p className="mt-10 mb-0 text-center text-[14px] text-faint">Works with {SOURCES.join(" · ")}</p>
        </section>

        <section className="px-3 pb-3 sm:px-6 sm:pb-6 lg:px-8">
          <div className="relative mx-auto max-w-[1424px] overflow-hidden rounded-[28px] border border-line px-4 py-20 text-center sm:px-6 md:py-28">
            <Wash className="opacity-90" />
            <div className="relative">
              <h2 className="m-0 mb-3.5 font-prose text-[36px] leading-[1.08] font-normal tracking-[-0.02em] sm:text-[52px]">
                Start with one open role
              </h2>
              <p className="mx-auto mb-8 max-w-[520px] text-[17px] leading-[1.55] text-mute">
                Create an account, paste the job description and review the plan Parley writes for it.
              </p>
              <Ctas />
            </div>
          </div>
        </section>
      </main>
      <Footer className="mt-6" />
    </>
  );
}
