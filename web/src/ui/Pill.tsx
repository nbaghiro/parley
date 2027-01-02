import type { ReactNode } from "react";

import { cx } from "./cx";

type PillTone = "neutral" | "good" | "warn" | "bad" | "need";

const TONES: Record<PillTone, string> = {
    neutral: "bg-soft text-mute",
    good: "bg-soft text-good",
    warn: "bg-soft text-warn",
    bad: "bg-soft text-bad",
    need: "bg-hl text-hl-ink",
};

export function Pill({ tone = "neutral", children }: { tone?: PillTone; children: ReactNode }) {
    return (
        <span
            className={cx(
                "inline-flex items-center gap-[5px] rounded-full px-[9px] py-0.5 text-xs font-medium whitespace-nowrap",
                TONES[tone],
            )}
        >
            {children}
        </span>
    );
}
