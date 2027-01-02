/* The auth client the app uses, chosen once at build time: VITE_AUTH_PROVIDER=dev picks the dev
   adapter (local work and most e2e specs), and anything else the API's own sign-in routes
   (lib/auth/neon.ts). The API decides which Neon Auth branch, or which stand-in, is behind them,
   so the build needs no auth URL of its own. */

import { createDevAuth } from "./dev";
import { createNeonAuth } from "./neon";
import type { AuthClient } from "./types";

let current: AuthClient | null = null;

export function getAuth(): AuthClient {
    // vite.config.ts works __DEV_AUTH__ out from VITE_AUTH_PROVIDER when it builds. A build without
    // VITE_AUTH_PROVIDER=dev sees a literal false here, so the dev adapter and its /api/dev routes
    // drop out of the production bundle (make image-check looks for them).
    current ??= __DEV_AUTH__ ? createDevAuth() : createNeonAuth();
    return current;
}

/** Test hook: use this client instead. Returns a function that restores the previous one. */
export function setAuth(next: AuthClient): () => void {
    const previous = current;
    current = next;
    return () => {
        current = previous;
    };
}
