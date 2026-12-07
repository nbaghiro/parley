/* What the auth pages share besides the form itself: the client they call, and the line sign-in
   shows when sign-up found the address already has an account. Kept apart from PasswordAuth.tsx
   so that file exports only its component. */

import { useMemo } from "react";

import { asPasswordClient, getAuth, type NeonAuthClient } from "@/lib/auth";

export const ACCOUNT_EXISTS =
  "There's already an account for this address. Sign in with its password, or use Forgot password to set a new one.";

/** The client the auth pages use: the API's routes, or with the dev adapter the same screens
    on top of the dev issuer. Built once per page, since the local one remembers the name from
    sign-up until the code arrives. */
export function usePasswordClient(): { client: NeonAuthClient; local: boolean } {
  const auth = getAuth();
  return useMemo(
    () => (auth.kind === "dev" ? { client: asPasswordClient(auth), local: true } : { client: auth, local: false }),
    [auth],
  );
}
