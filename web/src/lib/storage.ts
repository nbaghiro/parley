/* The browser's localStorage. A private window can withhold it, or throw on any use, so every
   read and write is guarded and falls back to a default. */

export function localStore(): Storage | undefined {
    try {
        return window.localStorage;
    } catch {
        return undefined;
    }
}

/** A remembered per-browser switch, such as a collapsed sidebar. */
export function readFlag(key: string, fallback = false): boolean {
    try {
        const value = localStore()?.getItem(key);
        return value === "1" ? true : value === "0" ? false : fallback;
    } catch {
        return fallback;
    }
}

export function writeFlag(key: string, value: boolean): void {
    try {
        localStore()?.setItem(key, value ? "1" : "0");
    } catch {
        // Not remembered, but the change still applies on this page.
    }
}
