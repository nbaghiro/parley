/* The frame for the signed-out pages: the mark, a Newsreader heading and a narrow column. */

import type { ReactNode } from "react";

import { MarkTile } from "@/ui/Mark";

export function AuthLayout({ title, lede, children, footer }: { title: string; lede?: ReactNode; children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="min-h-full overflow-auto bg-bg">
      <div className="mx-auto flex min-h-screen max-w-[400px] flex-col px-4 pt-[12vh] pb-12">
        <div className="mb-8 flex items-center gap-[9px]">
          <MarkTile />
          <b className="text-base font-semibold tracking-[-0.01em]">Parley</b>
        </div>
        <h1 className="m-0 mb-2 font-prose text-[30px] leading-[1.15] font-medium tracking-[-0.015em]">{title}</h1>
        {lede ? <div className="m-0 mb-6 text-[14.5px] leading-[1.55] text-mute">{lede}</div> : <div className="mb-4" />}
        {children}
        {footer ? <div className="mt-6 text-[13.5px] text-mute">{footer}</div> : null}
      </div>
    </div>
  );
}

export const linkClass = "font-medium text-ink underline decoration-line2 underline-offset-[3px] hover:decoration-ink";
