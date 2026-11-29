/* The marketing page: what signed-out visitors see at "/". It stays in the light theme whatever
   the visitor's system prefers. Sign in and sign up are one click away, and the logo on the auth
   pages comes back here. */

import { ProductDemo } from "@/screens/marketing/ProductDemo";
import { Link } from "@/ui/Link";
import { MarkTile } from "@/ui/Mark";

const PRIMARY =
  "inline-flex min-h-11 items-center justify-center rounded-[10px] border border-pri bg-pri px-[18px] text-[15px] font-medium text-pri-ink hover:opacity-[.88]";
const SECONDARY =
  "inline-flex min-h-11 items-center justify-center rounded-[10px] border border-line2 bg-card px-[18px] text-[15px] font-medium text-ink hover:border-faint";

const CONTROLS = [
  {
    title: "Approval",
    body: "Nothing sends until you approve it. You can loosen this per search once you trust the drafts.",
  },
  {
    title: "Your mailbox",
    body: "Messages go out from your own Gmail, within a daily limit and outside quiet hours you set.",
  },
  {
    title: "Where people came from",
    body: "Every candidate shows its source, and anyone who opts out is never contacted again.",
  },
  {
    title: "Hand-offs",
    body: "When a candidate asks about pay or wants to talk to a person, Parley stops and hands the thread to you.",
  },
];

function Ctas() {
  return (
    <div className="flex flex-wrap justify-center gap-2.5">
      <Link to="/signup" className={PRIMARY}>
        Create an account
      </Link>
      <Link to="/signin" className={SECONDARY}>
        Sign in
      </Link>
    </div>
  );
}

export function Landing() {
  return (
    <div data-theme="light" className="min-h-full overflow-auto bg-bg font-ui text-ink">
      <header className="border-b border-line">
        <div className="mx-auto flex h-16 max-w-[1180px] items-center gap-8 px-4 sm:px-6">
          <Link to="/" aria-label="Parley home" className="flex items-center gap-[9px] rounded-lg">
            <MarkTile />
            <b className="text-base font-semibold tracking-[-0.01em]">Parley</b>
          </Link>
          <nav aria-label="Main" className="hidden text-[14px] sm:flex">
            <a href="#control" className="text-mute hover:text-ink">
              What you control
            </a>
          </nav>
          <div className="ml-auto flex items-center gap-1.5 sm:gap-2">
            <Link to="/signin" className="rounded-lg px-3 py-2.5 text-[14px] font-medium hover:bg-soft2">
              Sign in
            </Link>
            <Link
              to="/signup"
              className="inline-flex min-h-9 items-center rounded-lg border border-pri bg-pri px-3.5 text-[14px] font-medium text-pri-ink hover:opacity-[.88]"
            >
              Create an account
            </Link>
          </div>
        </div>
      </header>

      <main>
        <section aria-labelledby="hero-title" className="mx-auto max-w-[1180px] px-4 pt-16 text-center sm:px-6 sm:pt-24">
          <h1
            id="hero-title"
            className="mx-auto mb-5 max-w-[920px] font-prose text-[42px] leading-[1.04] font-normal tracking-[-0.025em] sm:text-[72px]">
            Paste a job description. Approve who Parley finds and what it sends.
          </h1>
          <p className="mx-auto mb-8 max-w-[600px] text-[17px] leading-[1.55] text-mute sm:text-[18px]">
            Parley writes the search plan, scores candidates against it and drafts outreach from your Gmail, all in one
            conversation per role.
          </p>
          <Ctas />
        </section>

        <section aria-label="Product demo" className="mx-auto max-w-[1180px] px-4 pt-14 pb-24 sm:px-6 sm:pt-16 sm:pb-28">
          <ProductDemo />
        </section>

        <section id="control" aria-labelledby="control-title" className="scroll-mt-4 border-t border-line">
          <div className="mx-auto grid max-w-[1180px] gap-10 px-4 py-20 sm:px-6 md:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] md:gap-16 md:py-26">
            <div>
              <h2 id="control-title" className="m-0 mb-4 font-prose text-[34px] leading-[1.1] font-normal tracking-[-0.02em] sm:text-[44px]">
                Parley does the legwork. Decisions stay with you.
              </h2>
              <p className="m-0 text-[16px] leading-[1.6] text-mute">
                Your rules apply to every search. You can change them from the conversation or in Settings.
              </p>
            </div>
            <dl className="m-0">
              {CONTROLS.map((c, i) => (
                <div key={c.title} className={`border-t border-line py-5 ${i === CONTROLS.length - 1 ? "border-b" : ""}`}>
                  <dt className="mb-1.5 text-[15.5px] font-semibold">{c.title}</dt>
                  <dd className="m-0 text-[15px] leading-[1.6] text-mute">{c.body}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>

        <section className="border-t border-line bg-side">
          <div className="mx-auto max-w-[1180px] px-4 py-20 text-center sm:px-6 md:py-26">
            <h2 className="m-0 mb-3.5 font-prose text-[36px] leading-[1.08] font-normal tracking-[-0.02em] sm:text-[48px]">
              Start with one open role
            </h2>
            <p className="mx-auto mb-8 max-w-[520px] text-[17px] leading-[1.55] text-mute">
              Create an account, paste the job description and review the plan Parley writes for it.
            </p>
            <Ctas />
          </div>
        </section>
      </main>

      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-[1180px] flex-wrap items-center gap-4 px-4 py-7 text-[13px] text-mute sm:px-6">
          <span>For recruiters and hiring managers in Canada and the US.</span>
          <Link to="/signin" className="ml-auto hover:text-ink">
            Sign in
          </Link>
        </div>
      </footer>
    </div>
  );
}
