/* The clock behind each product video. A video is a list of timed beats; the clock gives the
   current time in the loop and the video renders whatever should be on screen at that moment.
   It runs only while the video is on screen and not paused, starts from the beginning the first
   time it's seen, and under reduced motion holds the finished state. */

import { useEffect, useRef, useState } from "react";

import { prefersReducedMotion } from "@/ui/theme";

/** How long the white veil takes between loops, in ms. */
export const VEIL = 450;

export function useClock(duration: number) {
    const ref = useRef<HTMLDivElement>(null);
    const reduced = prefersReducedMotion();
    const settled = duration - VEIL - 50;
    const [t, setT] = useState(reduced ? settled : 0);
    const [paused, setPaused] = useState(false);
    const [visible, setVisible] = useState(false);
    const now = useRef(reduced ? settled : 0);

    useEffect(() => {
        const el = ref.current;
        if (!el || typeof IntersectionObserver === "undefined") {
            setVisible(true);
            return;
        }
        const observer = new IntersectionObserver(
            (entries) => {
                setVisible(entries.some((e) => e.isIntersecting));
            },
            { threshold: 0.35 },
        );
        observer.observe(el);
        return () => {
            observer.disconnect();
        };
    }, []);

    useEffect(() => {
        if (reduced || paused || !visible) return;
        const startedAt = performance.now() - now.current;
        let last = now.current;
        let frame = 0;
        const tick = (stamp: number) => {
            const v = (stamp - startedAt) % duration;
            // About 30 updates a second is smooth enough and keeps the work small.
            if (v < last || v - last >= 33) {
                last = v;
                now.current = v;
                setT(v);
            }
            frame = requestAnimationFrame(tick);
        };
        frame = requestAnimationFrame(tick);
        return () => {
            cancelAnimationFrame(frame);
        };
    }, [reduced, paused, visible, duration]);

    return { ref, t, paused, setPaused, reduced };
}

/** The part of `text` typed by time `t`, typing from `start` to `end` ms. */
export function typed(text: string, t: number, start: number, end: number): string {
    if (t <= start) return "";
    if (t >= end) return text;
    return text.slice(0, Math.round((text.length * (t - start)) / (end - start)));
}

/** Whether `t` is in [from, to). */
export function during(t: number, from: number, to: number): boolean {
    return t >= from && t < to;
}
