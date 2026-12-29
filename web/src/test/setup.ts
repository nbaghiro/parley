/* jsdom has no matchMedia or scrollIntoView. The unit tests run as a visitor who prefers
   reduced motion, so a streamed reply shows at once and nothing steps on a timer; every other
   query reads as not matching, and scrolling does nothing. Defined rather than stubbed, so
   unstubGlobals leaves them in place between tests and a test can still stub its own. A file on
   the node environment has no window to stub. */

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
