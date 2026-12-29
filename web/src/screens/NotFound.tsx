/* The frame for an address with nothing behind it: a page that doesn't exist, or a search that
   isn't the recruiter's. */

import type { ReactNode } from "react";

import { Link } from "@/ui/Link";
import { TopBar } from "@/ui/TopBar";

export function NotFound({ title, children }: { title: string; children: ReactNode }) {
    return (
        <>
            <TopBar parts={[title]} />
            <div className="flex-1 overflow-auto">
                <div className="mx-auto max-w-[720px] px-6 pt-[12vh] pb-24 max-md:px-4">
                    <h1 className="m-0 mb-2 font-prose text-[34px] leading-[1.15] font-medium tracking-[-0.015em]">
                        {title}
                    </h1>
                    <div className="max-w-[60ch] text-[15px] leading-[1.6] text-mute [&_p]:my-2">
                        <p>{children}</p>
                        <p>
                            <Link
                                to="/"
                                className="font-medium text-ink underline underline-offset-[3px]"
                            >
                                Go to Today
                            </Link>
                        </p>
                    </div>
                </div>
            </div>
        </>
    );
}
