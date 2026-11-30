/* The auth client the app uses, chosen once from the build's environment:
   VITE_AUTH_PROVIDER=dev picks the dev adapter, fake-neon the Neon stand-in the e2e specs drive
   the production sign-in screens with, and anything else Neon Auth at VITE_NEON_AUTH_URL. */

import { createDevAuth } from "./dev";
import { createFakeNeonAuth } from "./fakeNeon";
import { createNeonAuth } from "./neon";
import { AuthFailure, type AuthClient, type AuthProviderKind, type NeonAuthClient } from "./types";

export type { AuthClient, AuthProviderKind, DemoAccount, DevAuthClient, NeonAuthClient } from "./types";
export { asCodeClient, DEV_GOOGLE_ACCOUNT } from "./dev";
export { AuthFailure } from "./types";

/** Neon Auth on the `dev` branch of the parley project. A public URL, not a secret. */
export const DEV_NEON_AUTH_URL = "https://ep-lingering-pine-bewzbzg8.neonauth.c-9.us-east-2.aws.neon.tech/neondb/auth";

export function providerFromEnv(value: string | undefined): AuthProviderKind {
  const v = value?.trim().toLowerCase();
  return v === "dev" || v === "fake-neon" ? v : "neon";
}

/** Shown on the sign-in screens of a production build that has no Neon Auth URL of its own. */
export const NOT_CONFIGURED = "Sign-in isn't set up on this site yet. Try again later.";

/**
 * The Neon Auth URL to use, or null when this build must refuse to sign anyone in. Development
 * falls back to the dev branch. A production build never does: accounts made on the dev branch
 * would otherwise sign in to production, so it needs VITE_NEON_AUTH_URL set to the main branch.
 */
export function neonUrlFor(neonUrl: string | undefined, production: boolean): string | null {
  const url = neonUrl?.trim().replace(/\/+$/, "") ?? "";
  if (!production) return url || DEV_NEON_AUTH_URL;
  return url && url !== DEV_NEON_AUTH_URL ? url : null;
}

/** A Neon client that refuses every sign-in, for a production build with no auth URL. */
function refusingNeonAuth(): NeonAuthClient {
  const refuse = async (): Promise<never> => {
    throw new AuthFailure(NOT_CONFIGURED, "not_configured");
  };
  return {
    kind: "neon",
    getToken: async () => null,
    signOut: async () => {},
    sendCode: refuse,
    verifyCode: refuse,
    google: refuse,
  };
}

export function createAuth(
  kind: AuthProviderKind,
  neonUrl: string | undefined,
  production: boolean = import.meta.env.PROD,
): AuthClient {
  if (kind === "dev") return createDevAuth();
  if (kind === "fake-neon") return createFakeNeonAuth();
  const url = neonUrlFor(neonUrl, production);
  if (url === null) {
    console.error(
      "VITE_NEON_AUTH_URL is unset or points at the dev branch. A production build needs the main branch's auth URL, so sign-in is refused.",
    );
    return refusingNeonAuth();
  }
  return createNeonAuth(url);
}

let current: AuthClient | null = null;

export function getAuth(): AuthClient {
  current ??= createAuth(providerFromEnv(import.meta.env.VITE_AUTH_PROVIDER), import.meta.env.VITE_NEON_AUTH_URL);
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
