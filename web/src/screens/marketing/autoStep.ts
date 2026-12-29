/* The home page's stepping blocks (roles, controls): they move to the next item on their own,
   hold while the pointer or keyboard focus is on them, and hold still under reduced motion. */

import { useEffect, useState, type FocusEvent } from "react";

import { prefersReducedMotion } from "@/ui/theme";

export function useAutoStep(count: number, stepMs: number) {
    const [at, setAt] = useState(0);
    const [hovered, setHovered] = useState(false);
    const [focused, setFocused] = useState(false);
    const held = hovered || focused;

    useEffect(() => {
        if (held || prefersReducedMotion()) return;
        const timer = window.setTimeout(() => {
            setAt((i) => (i + 1) % count);
        }, stepMs);
        return () => {
            window.clearTimeout(timer);
        };
    }, [at, held, count, stepMs]);

    const holdProps = {
        onMouseEnter: () => {
            setHovered(true);
        },
        onMouseLeave: () => {
            setHovered(false);
        },
        onFocus: () => {
            setFocused(true);
        },
        onBlur: (event: FocusEvent<HTMLElement>) => {
            if (!(
                event.relatedTarget instanceof Node &&
                event.currentTarget.contains(event.relatedTarget)
            ))
                setFocused(false);
        },
    };

    return { at, setAt, held, holdProps };
}
