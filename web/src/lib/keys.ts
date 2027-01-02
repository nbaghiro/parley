/* Keyboard helpers shared by the shell's shortcuts and the composer. */

type KeyLike = Pick<
    KeyboardEvent,
    "key" | "shiftKey" | "metaKey" | "ctrlKey" | "altKey" | "isComposing"
>;

/** True when focus is somewhere the recruiter types, so single-letter shortcuts stay out of the way. */
export function isTypingTarget(target: EventTarget | null): boolean {
    if (!(target instanceof HTMLElement)) return false;
    if (target.isContentEditable) return true;
    return (
        target.closest(
            "input, textarea, select, [contenteditable=''], [contenteditable='true']",
        ) !== null
    );
}

/** A bare letter press with no modifier, for shortcuts like N for New search. */
export function isPlainKey(event: KeyLike, key: string): boolean {
    return (
        event.key.toLowerCase() === key.toLowerCase() &&
        !event.metaKey &&
        !event.ctrlKey &&
        !event.altKey &&
        !event.shiftKey &&
        !event.isComposing
    );
}

/** Enter sends; Shift+Enter adds a line; Enter while an IME is composing does neither. */
export function shouldSubmit(event: KeyLike): boolean {
    return event.key === "Enter" && !event.shiftKey && !event.isComposing && !event.altKey;
}
