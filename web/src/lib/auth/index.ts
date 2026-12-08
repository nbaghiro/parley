/* The auth client the app uses, chosen once from the build's environment: VITE_AUTH_PROVIDER=dev
   picks the dev adapter (local work and most e2e specs), and anything else the API's own sign-in
   routes (lib/auth/neon.ts). The API decides which Neon Auth branch, or which stand-in, is behind
   them, so the build needs no auth URL of its own. */

import { createDevAuth } from "./dev";
import { createNeonAuth } from "./neon";
import type { AuthClient, AuthProviderKind } from "./types";

export type { AuthClient, AuthProviderKind, DemoAccount, DevAuthClient, NeonAuthClient, SignInNext } from "./types";
export { asPasswordClient, DEV_GOOGLE_ACCOUNT } from "./dev";
export { describeAuthError } from "./neon";
export { AuthFailure } from "./types";

export function providerFromEnv(value: string | undefined): AuthProviderKind {
  return value?.trim().toLowerCase() === "dev" ? "dev" : "neon";
}

export function createAuth(kind: AuthProviderKind): AuthClient {
  return kind === "dev" ? createDevAuth() : createNeonAuth();
}

let current: AuthClient | null = null;

export function getAuth(): AuthClient {
  // __DEV_AUTH__ is providerFromEnv(VITE_AUTH_PROVIDER) === "dev", worked out by vite.config.ts
  // when it builds. A build without VITE_AUTH_PROVIDER=dev sees a literal false here, so the
  // dev adapter and its /api/dev routes drop out of the production bundle (make image-check
  // looks for them).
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
