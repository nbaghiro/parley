/** Clamp a fit score to 0..100 and round it, so bars and labels agree. */
function clampFit(score: number): number {
    if (!Number.isFinite(score)) return 0;
    return Math.round(Math.min(100, Math.max(0, score)));
}

/** The fit score as a short bar and a number, right-aligned in a candidate row; "Not scored"
    before the person has been scored. */
export function FitScore({ score }: { score: number | null }) {
    if (score === null) {
        return <span className="text-right text-xs text-faint">Not scored</span>;
    }
    const fit = clampFit(score);
    return (
        <span
            className="flex items-center justify-end gap-2"
            aria-label={`Fit ${String(fit)} of 100`}
        >
            <span className="h-1 w-16 overflow-hidden rounded-sm bg-soft2">
                <i
                    className="block h-full rounded-sm bg-acc"
                    style={{ width: `${String(fit)}%` }}
                />
            </span>
            <b className="w-[22px] text-right font-mono text-[13px] font-medium">{fit}</b>
        </span>
    );
}
