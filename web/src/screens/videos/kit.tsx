/* Building blocks for the product videos: the app frame (sidebar, top bar, thread, composer),
   messages, status lines and a reveal wrapper. They reuse the static parts of the marketing
   demo's styles (demo.css, the pd-* classes) so every video looks like the same app, and add
   their own vd-* styles for motion that's driven by the clock instead of CSS keyframes. */

import type { ReactNode, RefObject } from "react";

import { cx } from "@/ui/cx";
import { Icon, type IconName } from "@/ui/Icon";
import { Mark } from "@/ui/Mark";

import { VEIL } from "./clock";

import "@/screens/marketing/demo.css";
import "./videos.css";

export function I({ name }: { name: IconName }) {
    return (
        <span className="pd-i">
            <Icon name={name} />
        </span>
    );
}

export function Tile() {
    return (
        <span className="pd-tile">
            <Mark fg="var(--pri-ink)" hl="var(--pri)" />
        </span>
    );
}

export function Av({ initials, hue, small }: { initials: string; hue: number; small?: boolean }) {
    return (
        <span
            className={cx("pd-av", small && "vd-av-sm")}
            style={{
                background: `hsl(${String(hue)} 45% var(--av-l))`,
                color: `hsl(${String(hue)} 45% var(--av-t))`,
            }}
        >
            {initials}
        </span>
    );
}

/** Shows its children with a short rise and fade once `on` is true, and folds them away when it
    isn't (at the start of each loop). */
export function Reveal({ on, children }: { on: boolean; children: ReactNode }) {
    return (
        <div className={cx("vd-rv", on && "on")}>
            <div>{children}</div>
        </div>
    );
}

export function Me({ children, time, day }: { children: ReactNode; time: string; day?: string }) {
    return (
        <div className="pd-in pd-me">
            {day ? <div className="pd-day">{day}</div> : null}
            <div className="pd-bubble">{children}</div>
            <span className="pd-meta pd-mono">Avery · {time}</span>
        </div>
    );
}

/** Who wrote a message from Parley. The main assistant has no role label; Planner, Sourcer,
    Writer and the morning brief name themselves. */
export function Who({ role, time }: { role?: string; time: string }) {
    return (
        <div className="pd-who">
            <span className="pd-glyph">
                <Mark fg="var(--ink)" />
            </span>
            <b>Parley</b>
            {role ? <span className="pd-role">{role}</span> : null}
            <span className="pd-time pd-mono">{time}</span>
        </div>
    );
}

export function Parley({
    role,
    time,
    children,
}: {
    role?: string;
    time: string;
    children: ReactNode;
}) {
    return (
        <div className="pd-in">
            <Who role={role} time={time} />
            {children}
        </div>
    );
}

/** The round play and pause button in the corner of the marketing demo and each video. */
export function PlayPause({
    paused,
    what,
    onToggle,
}: {
    paused: boolean;
    what: string;
    onToggle: () => void;
}) {
    return (
        <div className="pd-ctrl">
            <button
                type="button"
                className="pd-play"
                aria-label={paused ? `Play ${what}` : `Pause ${what}`}
                onClick={onToggle}
            >
                {paused ? (
                    <svg viewBox="0 0 24 24" fill="#fff" aria-hidden="true">
                        <path d="M7 4.5v15l12-7.5z" />
                    </svg>
                ) : (
                    <svg viewBox="0 0 24 24" fill="#fff" aria-hidden="true">
                        <path d="M6 4h4v16H6zM14 4h4v16h-4z" />
                    </svg>
                )}
            </button>
        </div>
    );
}

export function Status({ children }: { children: ReactNode }) {
    return (
        <div className="pd-in pd-status">
            <span className="pd-dot" />
            {children}
        </div>
    );
}

export function Btn({
    children,
    icon,
    primary,
    ghost,
    pressed,
}: {
    children: ReactNode;
    icon?: IconName;
    primary?: boolean;
    ghost?: boolean;
    pressed?: boolean;
}) {
    return (
        <span className={cx("pd-btn", primary && "p", ghost && "ghost", pressed && "vd-pressed")}>
            {icon ? <I name={icon} /> : null}
            {children}
        </span>
    );
}

export interface SideSearch {
    title: string;
    state: "live" | "draft" | "paused";
    count?: number;
    show?: boolean;
}

interface ComposerState {
    text: string;
    placeholder: string;
    /** The send button turns dark once there's something to send, and dips when pressed. */
    armed?: boolean;
    pressed?: boolean;
    /** Centred in the empty screen (Today, New search) instead of docked at the bottom. */
    centered?: boolean;
    chips?: string[];
    /** Shown above the composer while it's centred, such as Today's greeting. */
    above?: ReactNode;
    /** Shown under the composer while it's centred, such as what needs you. */
    below?: ReactNode;
}

function Composer({ c }: { c: ComposerState }) {
    return (
        <div className={cx("vd-bottom", c.centered && "center")}>
            {c.above ? <div className={cx("vd-above", c.centered && "on")}>{c.above}</div> : null}
            {c.chips?.length ? (
                <div className={cx("vd-chips", !c.centered && "on")}>
                    {c.chips.map((chip) => (
                        <span key={chip}>{chip}</span>
                    ))}
                </div>
            ) : null}
            <div className="pd-comp">
                <span className="vd-comp-line">
                    {c.text ? (
                        <span className="vd-typed">
                            {c.text}
                            <i className="vd-caret" />
                        </span>
                    ) : (
                        <span className="vd-ph">{c.placeholder}</span>
                    )}
                </span>
                <span className="pd-comp-row">
                    <I name="plus" />
                    <span className="pd-comp-rule">
                        <span className="pd-gdot" />
                        You approve every message before it sends
                    </span>
                    <span
                        className={cx(
                            "pd-send",
                            "vd-send",
                            (c.armed === true || c.text !== "") && "armed",
                            c.pressed && "vd-pressed",
                        )}
                    >
                        <I name="arrowUp" />
                    </span>
                </span>
            </div>
            {c.below ? <div className={cx("vd-below", c.centered && "on")}>{c.below}</div> : null}
        </div>
    );
}

export function Frame({
    label,
    t,
    duration,
    nav,
    needs,
    searches,
    activeSearch,
    top,
    composer,
    overlay,
    sheet,
    children,
}: {
    label: string;
    t: number;
    duration: number;
    nav: "today" | "needs" | "rules" | "search";
    needs: number;
    searches: SideSearch[];
    activeSearch?: string;
    top: ReactNode;
    composer?: ComposerState | null;
    overlay?: ReactNode;
    /** A panel over the whole window, like the app's candidate sheet, with a scrim behind it. */
    sheet?: { open: boolean; content: ReactNode };
    children: ReactNode;
}) {
    const veil = t < 120 || t > duration - VEIL;
    return (
        <div className="pd" role="img" aria-label={label}>
            <div className="pd-side" aria-hidden="true">
                <div className="pd-brand">
                    <Tile />
                    <span>Parley</span>
                    <span className="pd-brand-x">
                        <I name="sidebar" />
                    </span>
                </div>
                <div className="pd-new">
                    <I name="plus" />
                    <span>New search</span>
                    <span className="pd-kbd">N</span>
                </div>
                <div className={cx("pd-nav", nav === "today" && "on")}>
                    <I name="home" />
                    <span>Today</span>
                </div>
                <div className={cx("pd-nav", nav === "needs" && "on")}>
                    <I name="inbox" />
                    <span>Needs you</span>
                    {needs ? <span className="pd-count vd-count">{needs}</span> : null}
                </div>
                <div className="pd-label">Searches</div>
                {searches.map((s) => (
                    <div
                        key={s.title}
                        className={cx(
                            "pd-nav",
                            "vd-snav",
                            s.show === false && "hide",
                            nav === "search" && activeSearch === s.title && "on",
                        )}
                    >
                        <span
                            className={cx(
                                "pd-sdot",
                                s.state === "live" && "pd-sdot-on",
                                s.state === "paused" && "vd-sdot-paused",
                            )}
                        />
                        <span className="pd-ell">{s.title}</span>
                        {s.count ? <span className="pd-count">{s.count}</span> : null}
                    </div>
                ))}
                <div className="pd-side-foot">
                    <div className={cx("pd-nav", nav === "rules" && "on")}>
                        <I name="shield" />
                        <span>Ground rules</span>
                    </div>
                    <div className="pd-nav">
                        <I name="settings" />
                        <span>Settings</span>
                    </div>
                    <div className="pd-me-row">
                        <Av initials="AC" hue={330} />
                        <span className="pd-me-t">
                            <b>Avery Chen</b>
                            <small>avery@northwind.example</small>
                        </span>
                        <I name="logout" />
                    </div>
                </div>
            </div>

            <div className="pd-main vd-main" aria-hidden="true">
                <div className="pd-top">{top}</div>
                {composer ? (
                    <>
                        <div className="vd-thread">
                            <div className="pd-col">{children}</div>
                        </div>
                        <Composer c={composer} />
                    </>
                ) : (
                    <div className="vd-page">{children}</div>
                )}
                {overlay}
            </div>
            {sheet ? (
                <>
                    <div className={cx("vd-scrim", sheet.open && "on")} />
                    <div className={cx("vd-sheet", sheet.open && "on")}>{sheet.content}</div>
                </>
            ) : null}
            <div className={cx("vd-veil", veil && "on")} />
        </div>
    );
}

/** The window chrome, the frame and the play and pause control around each video. */
export function Screen({
    clock,
    children,
}: {
    clock: {
        ref: RefObject<HTMLDivElement | null>;
        paused: boolean;
        setPaused: (p: boolean) => void;
        reduced: boolean;
    };
    children: ReactNode;
}) {
    const { ref, paused, setPaused, reduced } = clock;
    return (
        <div ref={ref} className="pd-wrap">
            <div className="pd-window">
                <div className="pd-chrome" aria-hidden="true">
                    <span />
                    <span />
                    <span />
                </div>
                <div className="relative">
                    {children}
                    {reduced ? null : (
                        <PlayPause
                            paused={paused}
                            what="video"
                            onToggle={() => {
                                setPaused(!paused);
                            }}
                        />
                    )}
                </div>
            </div>
        </div>
    );
}
