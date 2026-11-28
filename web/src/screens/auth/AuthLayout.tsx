/* The frame for the signed-out pages: the form on the left, and on wide screens a panel on the
   right that shows what Parley does with a static preview of a conversation. */

import type { ReactNode } from "react";

import { Avatar } from "@/ui/Avatar";
import { FitScore } from "@/ui/FitScore";
import { MarkTile } from "@/ui/Mark";

export function AuthLayout({ title, lede, children, footer }: { title: string; lede?: ReactNode; children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="min-h-full overflow-auto bg-bg">
      <div className="grid min-h-screen lg:grid-cols-[minmax(0,1fr)_minmax(0,1.08fr)]">
        <div className="flex min-h-screen flex-col px-6 py-7 sm:px-10">
          <div className="flex items-center gap-[9px]">
            <MarkTile />
            <b className="text-base font-semibold tracking-[-0.01em]">Parley</b>
          </div>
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

const PEOPLE = [
  { name: "Maya Okafor", role: "Staff Engineer, Payments · Toronto", fit: 92 },
  { name: "Daniel Reyes", role: "Senior Backend Engineer · Remote", fit: 87 },
  { name: "Priya Natarajan", role: "Backend Lead, Fintech · Vancouver", fit: 81 },
];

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

/* Decorative: built from the same pieces as the thread, with sample people. */
function Preview() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-3 select-none">
      <div className="rounded-[14px] border border-line bg-card p-4 shadow-[var(--pop)]">
        <div className="mb-2 flex items-center gap-2 text-[12.5px]">
          <MarkTile size={20} markSize={12} />
          <b className="font-semibold">Parley</b>
          <span className="text-faint">Sourcer</span>
          <span className="ml-auto font-mono text-[11.5px] text-faint">7:02</span>
        </div>
        <p className="m-0 mb-3 font-prose text-[15.5px] leading-[1.55]">
          I scored 38 new people overnight. These three clear your bar for Senior Backend Engineer, Payments.
        </p>
        <div className="overflow-hidden rounded-[10px] border border-line">
          {PEOPLE.map((p, i) => (
            <div
              key={p.name}
              className={`grid grid-cols-[30px_minmax(0,1fr)_auto] items-center gap-3 px-3 py-2.5 ${i ? "border-t border-line" : ""}`}
            >
              <Avatar name={p.name} />
              <div className="min-w-0">
                <b className="block text-[13px] font-medium">{p.name}</b>
                <small className="block truncate text-[12px] text-mute">{p.role}</small>
              </div>
              <FitScore score={p.fit} />
            </div>
          ))}
        </div>
      </div>
      <div className="ml-8 flex items-center gap-3 rounded-[14px] border border-hl-line bg-hl px-4 py-3 shadow-[var(--comp)]">
        <b className="text-[12.5px] font-semibold text-hl-ink">Needs you</b>
        <span className="min-w-0 flex-1 truncate text-[13px] text-hl-ink">Maya's intro email is ready.</span>
        <span className="rounded-[8px] bg-pri px-2.5 py-1 text-[12px] font-medium text-pri-ink">Review</span>
      </div>
    </div>
  );
}

export const linkClass = "font-medium text-ink underline decoration-line2 underline-offset-[3px] hover:decoration-ink";
