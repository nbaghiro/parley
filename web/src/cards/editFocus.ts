/* Where focus goes when a card's editor opens and closes. Opening moves it into the editor's
   main box, with the caret after the text so typing adds to it; closing returns it to the card,
   so its keyboard shortcuts keep working.

   The move happens in a layout effect, as the editor is committed, rather than on a later frame.
   A focus moved a frame later lands after whatever the recruiter did in between: a quick click
   into the subject line would have the next keystrokes go to the message instead (a Backspace
   meant for the subject deletes the message's first letter). Closing only takes focus back when
   it was in the card or nowhere, never from somewhere the recruiter has since moved to. */

import { useCallback, useLayoutEffect, useRef, type RefObject } from "react";

type Target = "box" | "frame";

export function useEditFocus(
    editing: boolean,
    frame: RefObject<HTMLElement | null>,
    box: RefObject<HTMLElement | null>,
): { focusBox: () => void; focusFrame: () => void } {
    const next = useRef<Target | null>(null);

    useLayoutEffect(() => {
        const target = next.current;
        next.current = null;
        if (target === "box") {
            const el = box.current;
            el?.focus();
            if (el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement)
                el.setSelectionRange(el.value.length, el.value.length);
        } else if (target === "frame") {
            const active = document.activeElement;
            if (!active || active === document.body || frame.current?.contains(active))
                frame.current?.focus();
        }
    }, [editing, frame, box]);

    const focusBox = useCallback(() => {
        next.current = "box";
    }, []);
    const focusFrame = useCallback(() => {
        next.current = "frame";
    }, []);
    return { focusBox, focusFrame };
}
