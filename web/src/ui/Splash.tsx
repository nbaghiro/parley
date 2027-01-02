/* The loading screen: the mark on a larger tile, its two speech forms drifting apart and meeting
   again in a slow loop. Where they meet, the overlap (the agreement in the mark) opens up and the
   tile lifts a little, then they part. The screen fades in after a beat so a quick load never
   flashes it, and a caption follows a moment later for a slow one. Under reduced motion the mark
   holds still with the overlap showing. Styles are in splash.css. */

import { MARK_BACK, MARK_FRONT, MARK_OVERLAP } from "./Mark";

import "./splash.css";

/** The animated mark on its tile. */
function LoadingMark({ size = 64 }: { size?: number }) {
    return (
        <span
            className="splash-tile grid place-items-center bg-pri text-pri-ink"
            style={{ width: size, height: size, borderRadius: Math.round(size * 0.3) }}
        >
            <svg
                width={size * 0.6}
                height={size * 0.6}
                viewBox="0 0 32 32"
                aria-hidden="true"
                overflow="visible"
            >
                <path className="splash-back" d={MARK_BACK} fill="var(--pri-ink)" opacity=".55" />
                <path className="splash-front" d={MARK_FRONT} fill="var(--pri-ink)" />
                <path className="splash-overlap" d={MARK_OVERLAP} fill="var(--pri)" />
            </svg>
        </span>
    );
}

export function Splash({ label = "Loading", caption }: { label?: string; caption?: string }) {
    return (
        <div
            className="splash grid h-full place-items-center bg-bg"
            aria-busy="true"
            aria-label={label}
        >
            <div className="flex flex-col items-center gap-5">
                <LoadingMark />
                {caption ? (
                    <p role="status" className="splash-caption m-0 text-[13px] text-mute">
                        {caption}
                    </p>
                ) : null}
            </div>
        </div>
    );
}
