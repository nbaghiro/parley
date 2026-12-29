/* The pieces Ground rules and Settings share (d2's Ground rules): short sections of sentences
   with the values inline, so each rule reads the way Parley applies it. */

import type { ReactNode } from "react";

export function Section({
    title,
    sub,
    right,
    children,
    id,
}: {
    title: string;
    sub?: string;
    right?: ReactNode;
    children: ReactNode;
    id?: string;
}) {
    return (
        <section className="mt-[34px]" id={id}>
            <h2 className="m-0 mb-2.5 flex items-baseline gap-2.5 text-sm font-semibold">
                {title}
                {sub ? <small className="text-[12.5px] font-normal text-faint">{sub}</small> : null}
                {right ? <span className="ml-auto self-center">{right}</span> : null}
            </h2>
            {children}
        </section>
    );
}

export function Sentence({ children, error }: { children: ReactNode; error?: string }) {
    return (
        <div className="border-t border-line px-4 py-[13px] first:border-t-0">
            <div className="flex flex-wrap items-center gap-x-1.5 gap-y-2 font-prose text-[16.5px] leading-[1.5]">
                {children}
            </div>
            {error ? <p className="m-0 mt-1.5 font-ui text-[12.5px] text-bad">{error}</p> : null}
        </div>
    );
}

export const inlineInput =
    "border-0 border-b-[1.5px] border-dashed border-line2 bg-transparent px-0.5 text-center font-prose text-[16.5px] font-semibold text-ink outline-none focus:border-acc aria-[invalid=true]:border-bad";
