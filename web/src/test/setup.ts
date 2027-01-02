/* jsdom has no matchMedia or scrollIntoView. The unit tests run as a visitor who prefers
   reduced motion, so a streamed reply shows at once and nothing steps on a timer; every other
   query reads as not matching, and scrolling does nothing. Defined rather than stubbed, so
   unstubGlobals leaves them in place between tests and a test can still stub its own. A file on
   the node environment has no window to stub. */

import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";

// A screen's first render in a file pays for its imports, which takes longer than the default
// second for findBy when coverage is on and the machine is busy.
configure({ asyncUtilTimeout: 3000 });

// Without vitest globals Testing Library can't unmount on its own, and a hook left mounted keeps
// its poll timer running into the next file.
afterEach(cleanup);

// What a screen keeps for its tab across a reload (lib/storage.ts), such as the sign-up code step,
// mustn't carry into the next test.
afterEach(() => {
    if (typeof window !== "undefined") window.sessionStorage.clear();
});

const REDUCED_MOTION = "(prefers-reduced-motion: reduce)";

type StillQuery = Pick<
    MediaQueryList,
    "matches" | "media" | "onchange" | "addEventListener" | "removeEventListener" | "dispatchEvent"
>;

function mediaQuery(query: string): StillQuery {
    return {
        matches: query === REDUCED_MOTION,
        media: query,
        onchange: null,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        dispatchEvent: () => false,
    };
}

if (typeof window !== "undefined") {
    Object.defineProperty(window, "matchMedia", {
        configurable: true,
        writable: true,
        value: mediaQuery,
    });
    Object.defineProperty(Element.prototype, "scrollIntoView", {
        configurable: true,
        writable: true,
        value: () => undefined,
    });
}
