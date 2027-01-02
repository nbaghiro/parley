/* The layout for the Privacy Policy and Terms: a title, the date they last changed, a contents
   list on wide screens and numbered sections. */

import type { ReactNode } from "react";

import { LEGAL_UPDATED } from "@/lib/site";

import { SiteLayout } from "./SiteLayout";

export interface LegalSection {
    id: string;
    title: string;
    body: ReactNode;
}

export function LegalPage({
    title,
    path,
    intro,
    sections,
}: {
    title: string;
    path: string;
    intro: ReactNode;
    sections: LegalSection[];
}) {
    return (
        <SiteLayout title={title} path={path}>
            <div className="mx-auto grid max-w-[1180px] gap-12 px-4 pt-16 pb-24 sm:px-6 sm:pt-24 lg:grid-cols-[220px_minmax(0,1fr)] lg:gap-16">
                <nav aria-label="Contents" className="hidden lg:block">
                    <div className="sticky top-8">
                        <p className="m-0 mb-3 text-[13px] font-medium text-faint">Contents</p>
                        <ol className="m-0 flex list-none flex-col gap-2 p-0 text-[13.5px]">
                            {sections.map((s, i) => (
                                <li key={s.id}>
                                    <a href={`#${s.id}`} className="text-mute hover:text-ink">
                                        {i + 1}. {s.title}
                                    </a>
                                </li>
                            ))}
                        </ol>
                    </div>
                </nav>
                <article className="max-w-[720px]">
                    <h1 className="m-0 mb-3 font-prose text-[40px] leading-[1.08] font-normal tracking-[-0.025em] sm:text-[52px]">
                        {title}
                    </h1>
                    <p className="m-0 mb-10 text-[14px] text-faint">Last updated {LEGAL_UPDATED}</p>
                    <div className="mb-12 text-[16px] leading-[1.7] text-mute">{intro}</div>
                    {sections.map((s, i) => (
                        <section
                            key={s.id}
                            id={s.id}
                            className="scroll-mt-8 border-t border-line pt-8 pb-4"
                        >
                            <h2 className="m-0 mb-4 text-[19px] font-semibold text-ink">
                                {i + 1}. {s.title}
                            </h2>
                            <div className="text-[15.5px] leading-[1.7] text-mute">{s.body}</div>
                        </section>
                    ))}
                </article>
            </div>
        </SiteLayout>
    );
}

export function P({ children }: { children: ReactNode }) {
    return <p className="m-0 mb-4">{children}</p>;
}

export function List({ items }: { items: ReactNode[] }) {
    return (
        <ul className="m-0 mb-4 flex list-disc flex-col gap-2 pl-5 marker:text-faint">
            {items.map((item, i) => (
                <li key={i}>{item}</li>
            ))}
        </ul>
    );
}

export function B({ children }: { children: ReactNode }) {
    return <b className="font-semibold text-ink">{children}</b>;
}

export function Mail({ to }: { to: string }) {
    return (
        <a
            href={`mailto:${to}`}
            className="font-medium text-ink underline decoration-line2 underline-offset-[3px]"
        >
            {to}
        </a>
    );
}
