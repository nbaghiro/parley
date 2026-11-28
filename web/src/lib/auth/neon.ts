/* Neon Auth (Neon's managed Better Auth) through @neondatabase/neon-js. The client keeps the
   session in Neon's cookie on the auth domain. getSession() calls GET /get-session, whose
   `set-auth-jwt` response header carries the JWT the API verifies; the SDK copies that header
   into `session.token`, over Better Auth's own opaque session token.

   Two things about the SDK (0.9.0-beta) this file relies on, both covered by the e2e specs in
   e2e/neon-sdk/, which run this adapter against a stand-in for Neon's endpoints:
   - It doesn't return Better Auth errors as `{ error }`. Its fetch throws on any non-2xx answer
     with an AuthApiError carrying the HTTP status, the server's message and Neon's own error
     code; Better Auth's code (INVALID_OTP and so on) is dropped. So a refusal is read from the
     thrown error, and only a failure with no status counts as the service being unreachable.
   - Without the header, `session.token` is the opaque session token, a credential for Neon
     rather than a JWT. That is never sent to the API. */

import { createAuthClient } from "@neondatabase/neon-js/auth";

import { TokenKeeper, readClaims } from "./token";
import { AuthFailure, type NeonAuthClient } from "./types";

type BetterAuthError = { message?: string; code?: string; status?: number } | null | undefined;

const CODES: Record<string, string> = {
  INVALID_OTP: "That code isn't right. Check the email and try again, or send a new code.",
  OTP_EXPIRED: "That code has expired. Send a new one.",
  TOO_MANY_ATTEMPTS: "Too many wrong codes. Send a new one and try again.",
  INVALID_EMAIL: "Enter a valid email address, like avery@company.com.",
};

/** Copy for a Better Auth error. Unknown codes fall back to `fallback`. */
export function describeAuthError(error: BetterAuthError, fallback: string): string {
  if (!error) return fallback;
  if (error.status === 429) return "Too many attempts. Wait a minute, then try again.";
  const known = error.code ? CODES[error.code] : undefined;
  return known ?? fallback;
}

/* Better Auth's codes for the messages it sends with them. The SDK keeps the message and drops
   the code, so the code is recovered from the message. */
const MESSAGE_CODES: Record<string, string> = {
  "invalid otp": "INVALID_OTP",
  "otp expired": "OTP_EXPIRED",
  "too many attempts": "TOO_MANY_ATTEMPTS",
  "invalid email": "INVALID_EMAIL",
};

/* Neon's own codes, for the ones the SDK replaces Better Auth's code and message with. */
const NEON_CODES: Record<string, string> = {
  email_address_invalid: "INVALID_EMAIL",
};

/**
 * The refusal in an error the SDK threw, or null when it threw without an HTTP status (the
 * request never got an answer).
 */
export function refusalFrom(thrown: unknown): BetterAuthError {
  if (!thrown || typeof thrown !== "object") return null;
  const { status, message, code } = thrown as { status?: unknown; message?: unknown; code?: unknown };
  if (typeof status !== "number" || status <= 0) return null;
  const text = typeof message === "string" ? message.trim().toLowerCase() : "";
  const known = MESSAGE_CODES[text] ?? (typeof code === "string" ? NEON_CODES[code] : undefined);
  return { status, message: typeof message === "string" ? message : undefined, code: known ?? (typeof code === "string" ? code : undefined) };
}

/** The JWT in a session, or null when what's there isn't one. */
export function jwtFrom(session: { token?: unknown } | null | undefined): string | null {
  const token = session?.token;
  return typeof token === "string" && readClaims(token) !== null ? token : null;
}

function fail(error: BetterAuthError, fallback: string): never {
  throw new AuthFailure(describeAuthError(error, fallback), error?.code ?? undefined);
}

const UNREACHABLE = "The sign-in service can't be reached. Check your connection and try again.";

async function call<T>(run: () => Promise<{ data: T | null; error: BetterAuthError }>, fallback: string): Promise<T | null> {
  let outcome: { data: T | null; error: BetterAuthError };
  try {
    outcome = await run();
  } catch (thrown) {
    const refusal = refusalFrom(thrown);
    if (refusal) fail(refusal, fallback);
    throw new AuthFailure(UNREACHABLE, "network");
  }
  if (outcome.error) fail(outcome.error, fallback);
  return outcome.data;
}

export function createNeonAuth(url: string): NeonAuthClient {
  const client = createAuthClient(url);
  const keeper = new TokenKeeper(async () => {
    try {
      const { data } = await client.getSession();
      return jwtFrom(data?.session);
    } catch {
      return null;
    }
  });

  return {
    kind: "neon",
    getToken: () => keeper.get(),
    async signOut() {
      keeper.clear();
      try {
        await client.signOut();
      } catch {
        // The local session is gone either way; the cookie expires on its own.
      }
    },
    async sendCode(email) {
      await call(
        () => client.emailOtp.sendVerificationOtp({ email, type: "sign-in" }),
        "The code couldn't be sent. Try again.",
      );
    },
    async verifyCode({ email, code, name }) {
      await call(
        () => client.signIn.emailOtp({ email, otp: code, ...(name ? { name } : {}) }),
        "Signing in didn't work. Try again.",
      );
      keeper.clear();
    },
    async google(returnTo) {
      const callbackURL = new URL(returnTo, window.location.origin).toString();
      await call(
        () => client.signIn.social({ provider: "google", callbackURL }),
        "Google sign-in couldn't start. Try again.",
      );
    },
  };
}
