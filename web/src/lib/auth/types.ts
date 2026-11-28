/* The sign-in methods the web app can use. Production and the real dev branch go through Neon
   Auth (email and a one-time code, or Google). With VITE_AUTH_PROVIDER=dev the app swaps in a
   local adapter that asks the API's dev issuer for a token, which is what Playwright drives. */

/** Which client to build. "fake-neon" builds a NeonAuthClient (kind "neon") for e2e. */
export type AuthProviderKind = "neon" | "dev" | "fake-neon";

type Common = {
  /** The JWT for the API's bearer header, refreshed before it expires. Null when signed out. */
  getToken(): Promise<string | null>;
  /** Ends the auth session. Resolves even when the auth service can't be reached. */
  signOut(): Promise<void>;
};

export type NeonAuthClient = Common & {
  kind: "neon";
  /** Emails a one-time code. Neon Auth creates the account on the first verified code. */
  sendCode(email: string): Promise<void>;
  /** Signs in with the code. `name` is used only when this creates the account. */
  verifyCode(input: { email: string; code: string; name?: string }): Promise<void>;
  /** Leaves for Google and comes back to `returnTo` (a same-site path) signed in. */
  google(returnTo: string): Promise<void>;
};

/** A demo account from `make seed`, as GET /api/dev/accounts lists it. */
export type DemoAccount = { email: string; name: string; stage: string; key?: string; lands?: "today" | "search" };

export type DevAuthClient = Common & {
  kind: "dev";
  /** The "Sign in as" list. */
  loadAccounts(): Promise<readonly DemoAccount[]>;
  signInAs(account: { email: string; name: string }): Promise<void>;
};

export type AuthClient = NeonAuthClient | DevAuthClient;

/** A failed auth call, with copy the recruiter can read. */
export class AuthFailure extends Error {
  readonly code: string | undefined;
  constructor(message: string, code?: string) {
    super(message);
    this.name = "AuthFailure";
    this.code = code;
  }
}
