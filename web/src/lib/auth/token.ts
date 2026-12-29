/* The bearer token the API wants, kept fresh. Neon Auth hands out JWTs that expire after 15
   minutes; the keeper reuses one until it is close to expiry, then asks the auth client for a
   new one, and never runs two refreshes at once. */

/** Refresh this long before the token expires, so a request never leaves with a dying token. */
const REFRESH_MARGIN_MS = 60_000;

function decodeSegment(segment: string): unknown {
    const base64 = segment.replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4);
    return JSON.parse(atob(padded));
}

/** The JWT's claims, or null when it isn't a readable JWT. Nothing here verifies a signature;
    the API does that. */
export function readClaims(jwt: string): Record<string, unknown> | null {
    const parts = jwt.split(".");
    if (parts.length !== 3 || !parts[1]) return null;
    try {
        const claims = decodeSegment(parts[1]);
        return claims && typeof claims === "object" && !Array.isArray(claims)
            ? Object.fromEntries<unknown>(Object.entries(claims))
            : null;
    } catch {
        return null;
    }
}

/** When the token expires, in milliseconds since the epoch, or null without an `exp` claim. */
export function expiresAt(jwt: string): number | null {
    const exp = readClaims(jwt)?.exp;
    return typeof exp === "number" && Number.isFinite(exp) ? exp * 1000 : null;
}

/** Usable for at least `margin` more milliseconds. A token without `exp` counts as fresh. */
export function isFresh(jwt: string, now: number, margin = REFRESH_MARGIN_MS): boolean {
    const exp = expiresAt(jwt);
    return exp === null || exp - margin > now;
}

/** Not yet expired at all. */
export function isAlive(jwt: string, now: number): boolean {
    const exp = expiresAt(jwt);
    return exp === null || exp > now;
}

export class TokenKeeper {
    private token: string | null = null;
    private pending: Promise<string | null> | null = null;
    private readonly fetchToken: () => Promise<string | null>;
    private readonly now: () => number;

    constructor(fetchToken: () => Promise<string | null>, now: () => number = Date.now) {
        this.fetchToken = fetchToken;
        this.now = now;
    }

    /** A token with time left on it, or null when signed out. */
    get(): Promise<string | null> {
        if (this.token && isFresh(this.token, this.now())) return Promise.resolve(this.token);
        this.pending ??= this.fetchToken()
            .then((token) => {
                // A token inside the margin is still sent while it lives; the next call tries again.
                this.token = token && isAlive(token, this.now()) ? token : null;
                return this.token;
            })
            .finally(() => {
                this.pending = null;
            });
        return this.pending;
    }

    /** Remember a token the sign-in call just returned. */
    set(token: string | null): void {
        this.token = token;
    }

    clear(): void {
        this.token = null;
    }
}
