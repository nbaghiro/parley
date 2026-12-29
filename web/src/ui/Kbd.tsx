import type { ReactNode } from "react";

export function Kbd({ children }: { children: ReactNode }) {
    return (
        <kbd className="rounded-[5px] border border-b-2 border-line2 bg-card px-[5px] text-faint">
            {children}
        </kbd>
    );
}
