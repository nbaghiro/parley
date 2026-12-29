/* Page changes that should animate between two screens, such as the composer moving from the
   middle of New search to the bottom of the search's thread. Uses the browser's View Transitions
   API where it exists and the visitor allows motion; otherwise the change happens at once. The
   composer carries `view-transition-name: composer` (thread/Composer.tsx), so the browser moves
   it from its old place to its new one. */

import { flushSync } from "react-dom";

import { prefersReducedMotion } from "@/ui/theme";

export function withViewTransition(change: () => void): void {
    if (!("startViewTransition" in document) || prefersReducedMotion()) {
        change();
        return;
    }
    document.startViewTransition(() => {
        flushSync(change);
    });
}
