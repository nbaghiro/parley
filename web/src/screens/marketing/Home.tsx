/* The home page: what signed-out visitors see at "/". */

import { AUDIENCE, CONTROLS, HEADLINE, LEDE, PRIMARY, SECONDARY } from "@/screens/marketing/copy";
import { ControlArt } from "@/screens/marketing/ControlArt";
import { ProductDemo } from "@/screens/marketing/ProductDemo";
import { RolesAndSources } from "@/screens/marketing/RolesAndSources";
import { SiteLayout, StartBand } from "@/screens/marketing/SiteLayout";
import { PLAN } from "@/lib/site";
import { Link } from "@/ui/Link";

export function Home() {
  return (
    <SiteLayout path="/">
      <section aria-labelledby="home-title" className="mx-auto max-w-[1180px] px-4 pt-12 text-center sm:px-6 sm:pt-16">
        <p className="mx-auto mb-5 inline-flex items-center rounded-full border border-line2 bg-card px-3 py-1 text-[13px] text-mute">
          {AUDIENCE}
        </p>
        <h1
          id="home-title"
          className="mx-auto mb-4 max-w-[820px] font-prose text-[40px] leading-[1.04] font-normal tracking-[-0.025em] text-balance sm:text-[64px]"
        >
          {HEADLINE}
        </h1>
        <p className="mx-auto mb-7 max-w-[720px] text-[17px] leading-[1.55] text-balance text-mute sm:text-[18px]">
          {LEDE}
        </p>
        <div className="flex flex-wrap justify-center gap-2.5">
          <Link to="/signup" className={PRIMARY}>
            Start your {PLAN.trialDays}-day trial
          </Link>
          <Link to="/how-it-works" className={SECONDARY}>
            How it works
          </Link>
        </div>
      </section>

      <section aria-label="Product demo" className="mx-auto max-w-[1440px] px-3 pt-10 pb-20 sm:px-6 sm:pt-12 lg:px-8">
        <div className="relative overflow-hidden rounded-[28px] border border-line bg-side px-3 pt-6 pb-3 sm:px-10 sm:pt-12 sm:pb-10 lg:px-16 lg:pt-16">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 [background-image:radial-gradient(var(--line2)_1px,transparent_1px)] [background-size:20px_20px] [mask-image:radial-gradient(ellipse_70%_60%_at_50%_0%,black,transparent)]"
          />
          <div className="relative">
            <ProductDemo />
          </div>
        </div>
      </section>

      <RolesAndSources />

      <section id="control" aria-labelledby="control-title" className="border-t border-line">
        <div className="mx-auto max-w-[1180px] px-4 py-20 sm:px-6 md:py-28">
          <div className="mx-auto mb-12 max-w-[640px] text-center">
            <h2
              id="control-title"
              className="m-0 mb-4 font-prose text-[34px] leading-[1.1] font-normal tracking-[-0.02em] sm:text-[46px]"
            >
              Parley does the legwork. Decisions stay with you.
            </h2>
            <p className="m-0 text-[16px] leading-[1.6] text-mute">
              Your rules apply to every search. You can change them from the conversation or in Ground rules.
            </p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            {CONTROLS.map((c) => (
              <div key={c.title} className="ca-card rounded-[18px] border border-line bg-card p-3 pb-6 sm:p-3 sm:pb-7">
                <ControlArt title={c.title} />
                <h3 className="m-0 mb-2 px-3 text-[16.5px] font-semibold sm:px-4">{c.title}</h3>
                <p className="m-0 px-3 text-[15px] leading-[1.6] text-mute sm:px-4">{c.body}</p>
              </div>
            ))}
          </div>
          <p className="mt-8 mb-0 text-center text-[14.5px] text-mute">
            How Gmail and LinkedIn access, keys and candidate data are handled is on the{" "}
            <Link to="/security" className="font-medium text-ink underline decoration-line2 underline-offset-[3px]">
              security page
            </Link>
            .
          </p>
        </div>
      </section>

      <StartBand withPrice />
    </SiteLayout>
  );
}
