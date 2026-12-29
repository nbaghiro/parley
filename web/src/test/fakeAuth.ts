/* A fake auth client for component tests. It follows the dev adapter's shape (a "Sign in as"
   list, and a fixed bearer token while signed in) or the production client's (password, code,
   reset and Google through the API, with the session in a cookie, so no token), and records
   what was asked of it. */

import { setTokenSource } from "@/lib/api/http";
import { setAuth } from "@/lib/auth/client";
import type { DemoAccount, DevAuthClient, NeonAuthClient } from "@/lib/auth/types";
import { AuthFailure } from "@/lib/auth/types";

const TEST_TOKEN = "test-token";

export const TEST_ACCOUNTS: readonly DemoAccount[] = [
    {
        key: "new",
        email: "demo.new@example.com",
        name: "Avery Chen",
        stage: "First sign-in, nothing set up",
        lands: "today",
    },
    {
        key: "active",
        email: "demo.active@example.com",
        name: "Sam Patel",
        stage: "A few weeks in, searches running",
        lands: "today",
    },
];

interface Log {
    calls: { method: string; args: unknown }[];
    signedIn: boolean;
}

function common(log: Log, token: string | null) {
    return {
        getToken: () => Promise.resolve(log.signedIn ? token : null),
        hasSession: () => Promise.resolve(log.signedIn),
        signOut: () => {
            log.calls.push({ method: "signOut", args: null });
            log.signedIn = false;
            return Promise.resolve();
        },
    };
}

/** The dev adapter. Restore with the returned `restore`. */
export function fakeDevAuth(
    options: { signedIn?: boolean; fail?: string; accountsFail?: boolean } = {},
) {
    const log: Log = { calls: [], signedIn: options.signedIn ?? false };
    const client: DevAuthClient = {
        kind: "dev",
        loadAccounts: () =>
            options.accountsFail
                ? Promise.reject(new Error("The API isn't running."))
                : Promise.resolve(TEST_ACCOUNTS),
        ...common(log, TEST_TOKEN),
        signInAs: (account) => {
            log.calls.push({ method: "signInAs", args: account });
            if (options.fail) return Promise.reject(new AuthFailure(options.fail));
            log.signedIn = true;
            return Promise.resolve();
        },
    };
    return install(client, log);
}

export const WRONG_CODE =
    "That code isn't right. Check the email and try again, or send a new code.";
export const WRONG_PASSWORD = "That email and password don't match.";

interface NeonOptions {
    signedIn?: boolean;
    /** The code that works; any other is refused. */
    code?: string;
    /** The password that works for sign-in; any other is refused. */
    password?: string;
    /** Sending a code fails with this line. */
    sendFails?: string;
    /** What sign-up answers. */
    signUp?: "code" | "sign-in";
    /** Password sign-in answers `verify` (an unconfirmed address) instead of signing in. */
    unverified?: boolean;
}

/** The production client, against the API's sign-in routes. */
export function fakeNeonAuth(options: NeonOptions = {}) {
    const log: Log = { calls: [], signedIn: options.signedIn ?? false };
    const right = options.code ?? "123456";
    const password = options.password ?? "correct horse";
    const record = (method: string, args: unknown) => log.calls.push({ method, args });
    const codeIn = (code: string) => {
        if (code !== right) return Promise.reject(new AuthFailure(WRONG_CODE, "wrong_code"));
        log.signedIn = true;
        return Promise.resolve();
    };
    const sent = () =>
        options.sendFails
            ? Promise.reject(new AuthFailure(options.sendFails, "rate_limited"))
            : Promise.resolve();
    const client: NeonAuthClient = {
        kind: "neon",
        ...common(log, null),
        signUp: (input) => {
            record("signUp", input);
            return Promise.resolve(options.signUp ?? "code");
        },
        verifyEmail: (input) => {
            record("verifyEmail", input);
            return codeIn(input.code);
        },
        signIn: (input) => {
            record("signIn", input);
            if (input.password !== password)
                return Promise.reject(new AuthFailure(WRONG_PASSWORD, "wrong_password"));
            if (options.unverified) return Promise.resolve("verify");
            log.signedIn = true;
            return Promise.resolve("signed-in");
        },
        sendCode: (email) => {
            record("sendCode", email);
            return sent();
        },
        signInWithCode: (input) => {
            record("signInWithCode", input);
            return codeIn(input.code);
        },
        requestReset: (email) => {
            record("requestReset", email);
            return sent();
        },
        resetPassword: async (input) => {
            record("resetPassword", input);
            await codeIn(input.code);
            return "signed-in";
        },
        google: (returnTo) => {
            record("google", returnTo);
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
