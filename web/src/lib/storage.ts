/* The browser's localStorage. A private window can withhold it, or throw on any use, so callers
   still guard their reads and writes and fall back to a default. */

export function localStore(): Storage | undefined {
    try {
        return window.localStorage;
    } catch {
        return undefined;
    }
}
