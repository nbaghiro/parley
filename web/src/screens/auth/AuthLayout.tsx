/* The frame for the signed-out pages: the form on the left, and on wide screens a panel on the
   right with a showcase of moments from different searches. Like the marketing site, the pages stay in the light
   theme whatever the visitor's system prefers. */

import type { ReactNode } from "react";

import { COMPANY } from "@/lib/site";
import { Link } from "@/ui/Link";
import { MarkTile } from "@/ui/Mark";

import { Showcase } from "./Showcase";

type Props = { title: string; lede?: ReactNode; children: ReactNode; footer?: ReactNode };
function Brand() {
  return (
    <Link to="/" aria-label="Parley home" className="flex w-fit items-center gap-[9px] rounded-lg">
      <MarkTile />
      <b className="text-base font-semibold tracking-[-0.01em]">Parley</b>
    </Link>
  );
}

function Form({ title, lede, children, footer }: Props) {
  return (
    <div className="w-full">
      <h1 className="m-0 mb-2 font-prose text-[34px] leading-[1.12] font-normal tracking-[-0.02em]">{title}</h1>
      {lede ? <div className="m-0 mb-7 text-[14.5px] leading-[1.55] text-mute">{lede}</div> : <div className="mb-6" />}
      {children}
      {footer ? <div className="mt-7 border-t border-line pt-5 text-[13.5px] text-mute">{footer}</div> : null}
    </div>
  );
}

function LegalLine({ className = "" }: { className?: string }) {
  return (
    <p className={`m-0 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px] text-faint ${className}`}>
      <span>
        © {new Date().getFullYear()} {COMPANY.legalName}
      </span>
      <Link to="/privacy" className="hover:text-ink">
        Privacy
      </Link>
      <Link to="/terms" className="hover:text-ink">
        Terms
      </Link>
      <Link to="/contact" className="hover:text-ink">
        Help
      </Link>
    </p>
  );
}

function Dots({ className = "" }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={`pointer-events-none absolute inset-0 [background-image:radial-gradient(var(--line2)_1px,transparent_1px)] [background-size:22px_22px] ${className}`}
    />
  );
}

export function AuthLayout(props: Props) {
  return (
    <div data-theme="light" className="min-h-full overflow-auto bg-bg text-ink">
      <div className="grid min-h-screen lg:grid-cols-[minmax(0,1fr)_minmax(0,1.08fr)]">
        <div className="flex min-h-screen flex-col px-6 py-7 sm:px-10">
          <Brand />
          <main className="flex flex-1 items-center justify-center py-12">
            <div className="w-full max-w-[380px]">
              <Form {...props} />
            </div>
          </main>
          <LegalLine />
        </div>
        <aside className="relative hidden overflow-hidden border-l border-line bg-side lg:flex lg:items-center lg:justify-center">
          <Dots className="opacity-60 [mask-image:radial-gradient(ellipse_at_center,black_30%,transparent_75%)]" />
          <div className="relative w-full max-w-[520px] px-10 py-16">
            <h2 className="m-0 mb-3 font-prose text-[30px] leading-[1.15] font-normal tracking-[-0.015em]">
              A recruiting assistant you approve at every step.
            </h2>
            <p className="m-0 mb-9 max-w-[46ch] text-[14.5px] leading-[1.6] text-mute">
              Tell Parley who you're hiring. It finds and scores candidates and drafts email and LinkedIn messages, and
              nothing sends until you approve it.
            </p>
            <Showcase />
          </div>
        </aside>
      </div>
    </div>
  );
}

export const linkClass = "font-medium text-ink underline decoration-line2 underline-offset-[3px] hover:decoration-ink";
