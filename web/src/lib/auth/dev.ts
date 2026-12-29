/* The dev adapter (VITE_AUTH_PROVIDER=dev): signs in as any address by asking the API's dev
   issuer for a token at POST /api/dev/token. The API only serves that route when it runs with
   AUTH_DEV_ISSUER=true, which it refuses in production. The chosen account is remembered in
   localStorage so a reload stays signed in, and a new token is minted when the old one nears
   expiry.

   An address whose local part ends in +unverified gets a token for an unconfirmed address, which
   the API refuses with a 401, so e2e specs can reach that refusal on the real stack. */

import { publicApi } from "@/lib/api/client";
import { localStore } from "@/lib/storage";

import { TokenKeeper, isFresh } from "./token";
import { AuthFailure, type DemoAccount, type DevAuthClient, type NeonAuthClient } from "./types";

export const DEV_SESSION_KEY = "parley.dev.session";

/** The demo accounts `make seed` creates (api/app/demo.py), one per stage a recruiter can be in.
    The list comes from GET /api/dev/accounts; this copy is shown only when that call fails, so
    the page still renders and a click explains what's wrong. */
const DEMO_ACCOUNTS: readonly DemoAccount[] = [
    {
        key: "new",
        email: "demo.new@example.com",
        name: "Avery Chen",
        stage: "First sign-in, nothing set up",
        lands: "today",
    },
    {
        key: "drafting",
        email: "demo.drafting@example.com",
        name: "Jordan Reyes",
        stage: "First search drafted, plan not started",
        lands: "search",
    },
    {
        key: "started",
        email: "demo.started@example.com",
        name: "Riley Morgan",
        stage: "First search live, nothing sourced yet",
        lands: "search",
    },
    {
        key: "active",
        email: "demo.active@example.com",
        name: "Sam Patel",
        stage: "A few weeks in, searches running",
        lands: "today",
    },
    {
        key: "outreach",
        email: "demo.outreach@example.com",
        name: "Casey Brooks",
        stage: "Writing to people, drafts waiting",
        lands: "today",
    },
    {
        key: "wrapped",
        email: "demo.wrapped@example.com",
        name: "Noor Haddad",
        stage: "Between roles, nothing waiting",
        lands: "today",
    },
];

/** The demo accounts the API knows, or the built-in copy when it can't say. */
async function fetchDemoAccounts(
    fallback: readonly DemoAccount[] = DEMO_ACCOUNTS,
): Promise<readonly DemoAccount[]> {
    try {
        const { data } = await publicApi.GET("/api/dev/accounts");
        return data?.length ? data : fallback;
    } catch {
        return fallback;
    }
}

/** True for an address the dev issuer should mint an unconfirmed token for (see the header). */
function isUnverifiedAddress(email: string): boolean {
    return (email.trim().toLowerCase().split("@")[0] ?? "").endsWith("+unverified");
}

interface Stored {
    email: string;
    name: string;
    token: string;
}

function readStored(): Stored | null {
    try {
        const raw = localStore()?.getItem(DEV_SESSION_KEY);
        if (!raw) return null;
        const value: unknown = JSON.parse(raw);
        if (
            !value ||
            typeof value !== "object" ||
            !("email" in value) ||
            !("name" in value) ||
            !("token" in value)
        )
            return null;
        const { email, name, token } = value;
        return typeof email === "string" && typeof name === "string" && typeof token === "string"
            ? { email, name, token }
            : null;
    } catch {
        return null;
    }
}

function writeStored(value: Stored | null): void {
    try {
        if (value) localStore()?.setItem(DEV_SESSION_KEY, JSON.stringify(value));
        else localStore()?.removeItem(DEV_SESSION_KEY);
    } catch {
        // Not remembered across reloads, but this page stays signed in.
    }
}

/** Mints a token for the address. `verified: false` mints one for an unconfirmed address, which
    the API's private routes refuse. */
export async function mintDevToken(email: string, name: string, verified = true): Promise<string> {
    let outcome;
    try {
        outcome = await publicApi.POST("/api/dev/token", { body: { email, name, verified } });
    } catch {
        throw new AuthFailure(
            "Parley's server can't be reached. Start the API, then try again.",
            "network",
        );
    }
    const { data, response } = outcome;
    if (response.status === 404) {
        throw new AuthFailure(
            "The API isn't running its dev issuer. Start it with AUTH_DEV_ISSUER=true.",
            "no_dev_issuer",
        );
    }
    if (!response.ok) {
        throw new AuthFailure(
            response.status >= 502 && response.status <= 504
                ? "Parley's server can't be reached. Start the API, then try again."
                : "The dev issuer didn't return a token. Check the API's log.",
            "dev_token_failed",
        );
    }
    if (!data?.token)
        throw new AuthFailure("The dev issuer didn't return a token. Check the API's log.");
    return data.token;
}

export function createDevAuth(): DevAuthClient {
    const keeper = new TokenKeeper(async () => {
        const stored = readStored();
        if (!stored) return null;
        if (isFresh(stored.token, Date.now())) return stored.token;
        try {
            const token = await mintDevToken(
                stored.email,
                stored.name,
                !isUnverifiedAddress(stored.email),
            );
            writeStored({ ...stored, token });
            return token;
        } catch {
            return null;
        }
    });

    return {
        kind: "dev",
        loadAccounts: () => fetchDemoAccounts(),
        getToken: () => keeper.get(),
        hasSession: async () => (await keeper.get()) !== null,
        signOut() {
            keeper.clear();
            writeStored(null);
            return Promise.resolve();
        },
        async signInAs({ email, name }) {
            const token = await mintDevToken(email, name, !isUnverifiedAddress(email));
            writeStored({ email, name, token });
            keeper.set(token);
        },
    };
}

/** The address Google signs in as when the app runs locally. */
export const DEV_GOOGLE_ACCOUNT = {
    email: "casey.google@example.com",
    name: "Casey Brooks",
} as const;

function nameFromEmail(email: string): string {
    const local = email.split("@")[0] ?? email;
    const words = local.split(/[._+-]+/).filter(Boolean);
    return words.length
        ? words.map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ")
        : email;
}

function checkCode(code: string): void {
    if (!/^\d{6}$/.test(code))
        throw new AuthFailure("That code isn't right. Check it and try again.", "wrong_code");
}

/** The production sign-in screens (password, code, reset and Google) on top of the dev issuer, so
    a local build looks and behaves like the real thing. No email is sent and nothing is stored:
    any password signs in as the address entered, any six digits pass as a code, and Google signs
    in as DEV_GOOGLE_ACCOUNT. */
export function asPasswordClient(dev: DevAuthClient): NeonAuthClient {
    // The name from sign-up, kept until the code arrives.
    const names = new Map<string, string>();
    const signInAs = (email: string) =>
        dev.signInAs({ email, name: names.get(email) ?? nameFromEmail(email) });
    return {
        kind: "neon",
        getToken: () => dev.getToken(),
        hasSession: () => dev.hasSession(),
        signOut: () => dev.signOut(),
        signUp({ name, email }) {
            names.set(email, name.trim() || nameFromEmail(email));
            return Promise.resolve("code");
        },
        async verifyEmail({ email, code }) {
            checkCode(code);
            await signInAs(email);
        },
        async signIn({ email }) {
            await signInAs(email);
            return "signed-in";
        },
        async sendCode() {
            // Nothing to send locally; the code screen says any six digits will do.
        },
        async signInWithCode({ email, code }) {
            checkCode(code);
            await signInAs(email);
        },
        async requestReset() {
            // As for sendCode.
        },
        async resetPassword({ email, code }) {
            checkCode(code);
            await signInAs(email);
            return "signed-in";
        },
        async google(returnTo) {
            await dev.signInAs(DEV_GOOGLE_ACCOUNT);
            window.location.assign(returnTo);
        },
    };
}
