/* The sign-in methods the web app can use. Production signs in through the API's own routes
   (/api/auth/*), which talk to Neon Auth and keep the session in the first-party
   `parley_session` cookie (.docs/neon-auth-plan.md, section 4). With VITE_AUTH_PROVIDER=dev the
   app swaps in a local adapter that asks the API's dev issuer for a bearer token, which is what
   most of Playwright drives. */

interface Common {
    /** A bearer token for the API, or null. The cookie client always answers null: its session
      rides in the cookie, which the browser sends on its own. */
    getToken(): Promise<string | null>;
    /** Whether there is a session to load the recruiter with. Throws the API's error when it
      can't say (unreachable, or sign-in unavailable). */
    hasSession(): Promise<boolean>;
    /** Ends the session. Resolves even when the server can't be reached. */
    signOut(): Promise<void>;
}

/** What a password sign-in led to: in, or a code to confirm the address (one was emailed). */
export type SignInNext = "signed-in" | "verify";

export type NeonAuthClient = Common & {
    kind: "neon";
    /** `code`: a code was emailed to confirm the address. `sign-in`: the address already has an
      account, so the recruiter should sign in instead. */
    signUp(input: { name: string; email: string; password: string }): Promise<"code" | "sign-in">;
    /** Confirms the address with the code from sign-up (or from signing in unconfirmed), and
      signs in. */
    verifyEmail(input: { email: string; code: string }): Promise<void>;
    signIn(input: { email: string; password: string }): Promise<SignInNext>;
    /** Emails a sign-in code. Resolves the same whether or not the address has an account. */
    sendCode(email: string): Promise<void>;
    signInWithCode(input: { email: string; code: string }): Promise<void>;
    /** Emails a reset code. Resolves the same whether or not the address has an account. */
    requestReset(email: string): Promise<void>;
    /** Sets the new password with the reset code, then signs in with it. */
    resetPassword(input: { email: string; code: string; password: string }): Promise<SignInNext>;
    /** Leaves for Google and comes back to `returnTo` (a same-site path) signed in. */
    google(returnTo: string): Promise<void>;
};

/** A demo account from `make seed`, as GET /api/dev/accounts lists it. */
export interface DemoAccount {
    email: string;
    name: string;
    stage: string;
    key?: string;
    lands?: "today" | "search";
    image?: string;
}

export type DevAuthClient = Common & {
    kind: "dev";
    /** The "Sign in as" list. */
    loadAccounts(): Promise<readonly DemoAccount[]>;
    signInAs(account: { email: string; name: string }): Promise<void>;
};

export type AuthClient = NeonAuthClient | DevAuthClient;

/** A failed auth call, with copy the recruiter can read and the API's code when it sent one. */
export class AuthFailure extends Error {
    readonly code: string | undefined;
    constructor(message: string, code?: string) {
        super(message);
        this.name = "AuthFailure";
        this.code = code;
    }
}
