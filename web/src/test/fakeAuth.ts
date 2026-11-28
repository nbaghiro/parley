/* A fake auth client for component tests. It follows the dev adapter's shape (a "Sign in as"
   list) or Neon's (email code and Google), records what was asked of it, and hands the API
   client a fixed token while signed in. */

import { setTokenSource } from "@/lib/api/http";
import { setAuth, type DemoAccount, type DevAuthClient, type NeonAuthClient } from "@/lib/auth";
import { AuthFailure } from "@/lib/auth/types";

export const TEST_TOKEN = "test-token";

export const TEST_ACCOUNTS: readonly DemoAccount[] = [
  { key: "new", email: "demo.new@example.com", name: "Avery Chen", stage: "First sign-in, nothing set up", lands: "today" },
  { key: "active", email: "demo.active@example.com", name: "Sam Patel", stage: "A few weeks in, searches running", lands: "today" },
];

type Log = { calls: { method: string; args: unknown }[]; signedIn: boolean };

function common(log: Log) {
  return {
    getToken: () => Promise.resolve(log.signedIn ? TEST_TOKEN : null),
    signOut: () => {
      log.calls.push({ method: "signOut", args: null });
      log.signedIn = false;
      return Promise.resolve();
    },
  };
}

/** The dev adapter. Restore with the returned `restore`. */
export function fakeDevAuth(options: { signedIn?: boolean; fail?: string } = {}) {
  const log: Log = { calls: [], signedIn: options.signedIn ?? false };
  const client: DevAuthClient = {
    kind: "dev",
    loadAccounts: () => Promise.resolve(TEST_ACCOUNTS),
    ...common(log),
    signInAs: (account) => {
      log.calls.push({ method: "signInAs", args: account });
      if (options.fail) return Promise.reject(new AuthFailure(options.fail));
      log.signedIn = true;
      return Promise.resolve();
    },
  };
  return install(client, log);
}

/** Neon Auth with a code that is right when it equals `code`. */
export function fakeNeonAuth(options: { signedIn?: boolean; code?: string; sendFails?: string } = {}) {
  const log: Log = { calls: [], signedIn: options.signedIn ?? false };
  const right = options.code ?? "123456";
  const client: NeonAuthClient = {
    kind: "neon",
    ...common(log),
    sendCode: (email) => {
      log.calls.push({ method: "sendCode", args: email });
      return options.sendFails ? Promise.reject(new AuthFailure(options.sendFails)) : Promise.resolve();
    },
    verifyCode: (input) => {
      log.calls.push({ method: "verifyCode", args: input });
      if (input.code !== right) {
        return Promise.reject(new AuthFailure("That code isn't right. Check the email and try again, or send a new code.", "INVALID_OTP"));
      }
      log.signedIn = true;
      return Promise.resolve();
    },
    google: (returnTo) => {
      log.calls.push({ method: "google", args: returnTo });
      return Promise.resolve();
    },
  };
  return install(client, log);
}

function install<T extends DevAuthClient | NeonAuthClient>(client: T, log: Log) {
  const unsetAuth = setAuth(client);
  const unsetToken = setTokenSource(() => client.getToken());
  return {
    client,
    log,
    restore: () => {
      unsetToken();
      unsetAuth();
    },
  };
}
