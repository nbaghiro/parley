/* The frame for the signed-out pages: the form on the left, and on wide screens a landscape on
   the right with a showcase of moments from different searches. Like the marketing site, the
   pages stay in the light theme whatever the visitor's system prefers. */

import type { ReactNode } from "react";

import { COMPANY } from "@/lib/site";
import { useLocation } from "@/lib/router";
import { Link } from "@/ui/Link";
import { MarkTile } from "@/ui/Mark";

import { Showcase } from "./Showcase";

interface Props {
    title: string;
    lede?: ReactNode;
    children: ReactNode;
    footer?: ReactNode;
}
function Brand() {
    return (
        <Link
            to="/"
            aria-label="Parley home"
            className="flex w-fit items-center gap-[9px] rounded-lg"
        >
            <MarkTile />
            <b className="text-base font-semibold tracking-[-0.01em]">Parley</b>
        </Link>
    );
}

function Form({ title, lede, children, footer }: Props) {
    return (
        <div className="w-full">
            <h1 className="m-0 mb-2 font-prose text-[34px] leading-[1.12] font-normal tracking-[-0.02em]">
                {title}
            </h1>
            {lede ? (
                <div className="m-0 mb-7 text-[14.5px] leading-[1.55] text-mute">{lede}</div>
            ) : (
                <div className="mb-6" />
            )}
            {children}
            {footer ? (
                <div className="mt-7 border-t border-line pt-5 text-[13.5px] text-mute">
                    {footer}
                </div>
            ) : null}
        </div>
    );
}

function LegalLine({ className = "" }: { className?: string }) {
    return (
        <p
            className={`m-0 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px] text-faint ${className}`}
        >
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

export function AuthLayout(props: Props) {
    // Each page has its own landscape: sign up one, sign in and password reset another.
    const { pathname } = useLocation();
    const scene = pathname.endsWith("/signup") ? "t-signup" : "t-signin";
    return (
        <div className="mx-page mx-auth" data-theme="light">
            <div className="mx-auth-grid">
                <div className="mx-auth-form">
                    <Brand />
                    <main>
                        <div style={{ width: "100%", maxWidth: "var(--auth-form)" }}>
                            <Form {...props} />
                        </div>
                    </main>
                    <LegalLine />
                </div>
                <aside className={`mx-auth-side mx-band ridge ${scene}`}>
                    <div className="mx-auth-side-in">
                        <h2>A recruiting assistant you approve at every step.</h2>
                        <Showcase />
                    </div>
                </aside>
            </div>
        </div>
    );
}

export const linkClass =
    "font-medium text-ink underline decoration-line2 underline-offset-[3px] hover:decoration-ink";
