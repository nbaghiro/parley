/* A stand-in for Neon Auth (VITE_AUTH_PROVIDER=fake-neon) so Playwright can drive the production
   sign-in screens (email and a one-time code, or Google) without calling Neon. It implements the
   same NeonAuthClient the real adapter does, so CodeAuth and GoogleButton render exactly as they
   do in production. Behind it, a verified code or a Google "redirect" mints a token from the
   API's dev issuer (POST /api/dev/token), which the API only serves with AUTH_DEV_ISSUER=true
   and refuses to start with in production, so this client can't sign anyone in there.

   The fake's rules, which the e2e specs rely on:
   - the code is always FAKE_NEON_CODE, and FAKE_NEON_EXPIRED_CODE answers "expired";
   - an address whose local part ends in +ratelimited is refused with Neon's 429;
   - an address whose local part ends in +resendfails gets its first code, and every later code
     for it (Send a new code) is refused with Neon's 429;
   - an address whose local part ends in +unreachable fails as if Neon were down;
   - an address whose local part ends in +unverified signs in at "Neon" but gets a token for an
     unconfirmed address, which the API refuses, so the screens show what happens when the auth
     service says yes and Parley's server says no;
   - Google signs in as FAKE_GOOGLE_ACCOUNT and comes back to the callback with a full page load,
     the way the real redirect does;
   - while localStorage holds a count under FAKE_GOOGLE_FAILS_KEY, each Google click uses one up
     and fails the way Neon answers an error ("Google sign-in couldn't start"), so a spec can fail
     the first click and let the next one through. */

import { isUnverifiedAddress as isUnverified, mintDevToken } from "./dev";
import { describeAuthError } from "./neon";
import { TokenKeeper, isFresh } from "./token";
import { AuthFailure, type NeonAuthClient } from "./types";

export const FAKE_NEON_SESSION_KEY = "parley.fake-neon.session";
export const FAKE_NEON_CODE = "424242";
export const FAKE_NEON_EXPIRED_CODE = "000000";
export const FAKE_GOOGLE_ACCOUNT = { email: "casey.google@example.com", name: "Casey Brooks" } as const;
export const FAKE_GOOGLE_FAILS_KEY = "parley.fake-neon.google-fails";

/** Uses up one queued Google failure, returning true when there was one. */
function takeGoogleFailure(): boolean {
  try {
    const left = Number(window.localStorage.getItem(FAKE_GOOGLE_FAILS_KEY) ?? "0");
    if (!Number.isFinite(left) || left <= 0) return false;
    if (left > 1) window.localStorage.setItem(FAKE_GOOGLE_FAILS_KEY, String(left - 1));
    else window.localStorage.removeItem(FAKE_GOOGLE_FAILS_KEY);
    return true;
  } catch {
    return false;
  }
}

const UNREACHABLE = "The sign-in service can't be reached. Check your connection and try again.";

type Stored = { email: string; name: string; token: string };

function readStored(): Stored | null {
  try {
    const raw = window.localStorage.getItem(FAKE_NEON_SESSION_KEY);
    if (!raw) return null;
    const value = JSON.parse(raw) as Partial<Stored>;
    return typeof value.email === "string" && typeof value.name === "string" && typeof value.token === "string"
      ? { email: value.email, name: value.name, token: value.token }
      : null;
  } catch {
    return null;
  }
}

function writeStored(value: Stored | null): void {
  try {
    if (value) window.localStorage.setItem(FAKE_NEON_SESSION_KEY, JSON.stringify(value));
    else window.localStorage.removeItem(FAKE_NEON_SESSION_KEY);
  } catch {
    // This page stays signed in; a reload won't.
  }
}

function localPart(email: string): string {
  return email.trim().toLowerCase().split("@")[0] ?? "";
}

function refuseByAddress(email: string): void {
  const local = localPart(email);
  if (local.endsWith("+unreachable")) throw new AuthFailure(UNREACHABLE, "network");
  if (local.endsWith("+ratelimited")) throw new AuthFailure(describeAuthError({ status: 429 }, ""), "429");
}

export function createFakeNeonAuth(): NeonAuthClient {
  const keeper = new TokenKeeper(async () => {
    const stored = readStored();
    if (!stored) return null;
    if (isFresh(stored.token, Date.now())) return stored.token;
    try {
      const token = await mintDevToken(stored.email, stored.name, !isUnverified(stored.email));
      writeStored({ ...stored, token });
      return token;
    } catch {
      return null;
    }
  });
  let pending: string | null = null;
  const sent = new Map<string, number>();

  async function signIn(email: string, name: string): Promise<void> {
    const token = await mintDevToken(email, name, !isUnverified(email));
    writeStored({ email, name, token });
    keeper.set(token);
  }

  return {
    kind: "neon",
    getToken: () => keeper.get(),
    async signOut() {
      keeper.clear();
      writeStored(null);
    },
    async sendCode(email) {
      refuseByAddress(email);
      const address = email.trim().toLowerCase();
      const count = sent.get(address) ?? 0;
      if (count > 0 && localPart(address).endsWith("+resendfails")) {
        throw new AuthFailure(describeAuthError({ status: 429 }, ""), "429");
      }
      sent.set(address, count + 1);
      pending = address;
    },
    async verifyCode({ email, code, name }) {
      const address = email.trim().toLowerCase();
      if (pending !== address) throw new AuthFailure(describeAuthError({ code: "OTP_EXPIRED" }, ""), "OTP_EXPIRED");
      if (code === FAKE_NEON_EXPIRED_CODE) {
        throw new AuthFailure(describeAuthError({ code: "OTP_EXPIRED" }, ""), "OTP_EXPIRED");
      }
      if (code !== FAKE_NEON_CODE) throw new AuthFailure(describeAuthError({ code: "INVALID_OTP" }, ""), "INVALID_OTP");
      await signIn(address, name ?? "");
      pending = null;
    },
    async google(returnTo) {
      if (takeGoogleFailure()) {
        throw new AuthFailure(describeAuthError({ status: 500 }, "Google sign-in couldn't start. Try again."), "500");
      }
      await signIn(FAKE_GOOGLE_ACCOUNT.email, FAKE_GOOGLE_ACCOUNT.name);
      window.location.assign(new URL(returnTo, window.location.origin).toString());
    },
  };
}
