/* The browser's localStorage and sessionStorage. A private window can withhold them, or throw on
   any use, so every read and write is guarded and falls back to a default. */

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

/** The browser's sessionStorage: this tab's, kept across a reload and gone when the tab closes.
    Guarded the same way as localStorage. */
export function sessionStore(): Storage | undefined {
    try {
        return window.sessionStorage;
    } catch {
        return undefined;
    }
}

/** What this tab kept under `key`, if `parse` accepts it. */
export function readSession<T>(key: string, parse: (value: unknown) => T | null): T | null {
    try {
        const text = sessionStore()?.getItem(key);
        return text ? parse(JSON.parse(text)) : null;
    } catch {
        return null;
    }
}

export function writeSession(key: string, value: unknown): void {
    try {
        sessionStore()?.setItem(key, JSON.stringify(value));
    } catch {
        // Not kept, so a reload starts over; the page itself still works.
    }
}

export function clearSession(key: string): void {
    try {
        sessionStore()?.removeItem(key);
    } catch {
        // Nothing was kept.
    }
}
