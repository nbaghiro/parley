/* The frame for the signed-out pages: the form on the left, and on wide screens a panel on the
   right that shows what Parley does with a static preview of a conversation. Like the marketing
   page, it stays in the light theme whatever the visitor's system prefers. */

import type { ReactNode } from "react";

import { Preview } from "@/screens/marketing/Preview";
import { Link } from "@/ui/Link";
import { MarkTile } from "@/ui/Mark";

export function AuthLayout({ title, lede, children, footer }: { title: string; lede?: ReactNode; children: ReactNode; footer?: ReactNode }) {
  return (
    <div data-theme="light" className="min-h-full overflow-auto bg-bg text-ink">
      <div className="grid min-h-screen lg:grid-cols-[minmax(0,1fr)_minmax(0,1.08fr)]">
        <div className="flex min-h-screen flex-col px-6 py-7 sm:px-10">
          <Link to="/" aria-label="Parley home" className="flex w-fit items-center gap-[9px] rounded-lg">
            <MarkTile />
            <b className="text-base font-semibold tracking-[-0.01em]">Parley</b>
          </Link>
          <main className="flex flex-1 items-center justify-center py-12">
            <div className="w-full max-w-[380px]">
              <h1 className="m-0 mb-2 font-prose text-[34px] leading-[1.12] font-medium tracking-[-0.02em]">{title}</h1>
              {lede ? <div className="m-0 mb-7 text-[14.5px] leading-[1.55] text-mute">{lede}</div> : <div className="mb-6" />}
              {children}
              {footer ? <div className="mt-7 border-t border-line pt-5 text-[13.5px] text-mute">{footer}</div> : null}
            </div>
          </main>
          <p className="m-0 text-[12.5px] text-faint">For recruiters and hiring managers in Canada and the US.</p>
        </div>
        <AuthPanel />
      </div>
    </div>
  );
}

function AuthPanel() {
  return (
    <aside className="relative hidden overflow-hidden border-l border-line bg-side lg:flex lg:items-center lg:justify-center">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 opacity-60 [background-image:radial-gradient(var(--line2)_1px,transparent_1px)] [background-size:22px_22px] [mask-image:radial-gradient(ellipse_at_center,black_30%,transparent_75%)]"
      />
      <div className="relative w-full max-w-[520px] px-10 py-16">
        <h2 className="m-0 mb-3 font-prose text-[28px] leading-[1.2] font-medium tracking-[-0.015em]">
          A recruiting assistant you approve at every step.
        </h2>
        <p className="m-0 mb-9 max-w-[46ch] text-[14.5px] leading-[1.6] text-mute">
          Paste a job description and Parley writes the search plan, scores candidates against it and drafts outreach
          from your Gmail. Nothing sends until you say so.
        </p>
        <Preview />
      </div>
    </aside>
  );
}

export const linkClass = "font-medium text-ink underline decoration-line2 underline-offset-[3px] hover:decoration-ink";
