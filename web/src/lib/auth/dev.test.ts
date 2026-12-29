import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fakeApi } from "@/test/fakeApi";
import { jwt } from "@/test/jwt";
import { must } from "@/test/must";

import {
    DEV_GOOGLE_ACCOUNT,
    DEV_SESSION_KEY,
    asPasswordClient,
    createDevAuth,
    mintDevToken,
} from "./dev";
import { AuthFailure } from "./types";

let restore: (() => void) | undefined;

beforeEach(() => {
    localStorage.clear();
});
afterEach(() => {
    restore?.();
    restore = undefined;
});

const future = () => Math.floor(Date.now() / 1000) + 900;

describe("the dev adapter", () => {
    it("mints a token for the account, remembers it and signs out", async () => {
        const token = jwt({ sub: "dev|a", exp: future() });
        const api = fakeApi({ "POST /api/dev/token": { body: { token, expires_in: 900 } } });
        restore = api.restore;
        const auth = createDevAuth();
        expect(await auth.getToken()).toBeNull();
        expect(await auth.hasSession()).toBe(false);
        await auth.signInAs({ email: "demo.fresh@example.com", name: "Avery Chen" });
        expect(await auth.getToken()).toBe(token);
        expect(await auth.hasSession()).toBe(true);
        expect(api.calls[0]?.body).toEqual({
            email: "demo.fresh@example.com",
            name: "Avery Chen",
            verified: true,
        });
        expect(JSON.parse(must(localStorage.getItem(DEV_SESSION_KEY)))).toMatchObject({
            email: "demo.fresh@example.com",
            token,
        });

        // A new page load reads the remembered session.
        expect(await createDevAuth().getToken()).toBe(token);

        await auth.signOut();
        expect(await auth.getToken()).toBeNull();
        expect(localStorage.getItem(DEV_SESSION_KEY)).toBeNull();
    });

    it("mints a new token when the remembered one is about to expire", async () => {
        const old = jwt({ sub: "dev|a", exp: Math.floor(Date.now() / 1000) + 10 });
        const fresh = jwt({ sub: "dev|a", exp: future() });
        localStorage.setItem(
            DEV_SESSION_KEY,
            JSON.stringify({ email: "a@x.co", name: "A", token: old }),
        );
        restore = fakeApi({
            "POST /api/dev/token": { body: { token: fresh, expires_in: 900 } },
        }).restore;
        expect(await createDevAuth().getToken()).toBe(fresh);
    });

    it("explains a missing dev issuer and an API that isn't running", async () => {
        restore = fakeApi({}).restore;
        await expect(mintDevToken("a@x.co", "A")).rejects.toMatchObject({ code: "no_dev_issuer" });
        restore();
        restore = fakeApi({ "POST /api/dev/token": { status: 502 } }).restore;
        await expect(mintDevToken("a@x.co", "A")).rejects.toThrow(/can't be reached/);
        restore();
        restore = fakeApi({ "POST /api/dev/token": { offSchema: {} } }).restore;
        await expect(mintDevToken("a@x.co", "A")).rejects.toBeInstanceOf(AuthFailure);
    });

    it("ignores a remembered session it can't read", async () => {
        localStorage.setItem(DEV_SESSION_KEY, "{not json");
        expect(await createDevAuth().getToken()).toBeNull();
    });
});

describe("the production screens on the dev issuer", () => {
    it("signs up with the name given, once any six digits arrive", async () => {
        const token = jwt({ sub: "dev|a", exp: future() });
        const api = fakeApi({ "POST /api/dev/token": { body: { token, expires_in: 900 } } });
        restore = api.restore;
        const auth = asPasswordClient(createDevAuth());
        await expect(
            auth.signUp({ name: " Avery Chen ", email: "avery@example.com", password: "anything" }),
        ).resolves.toBe("code");
        await expect(auth.verifyEmail({ email: "avery@example.com", code: "12" })).rejects.toThrow(
            /isn't right/,
        );
        await auth.verifyEmail({ email: "avery@example.com", code: "123456" });
        expect(await auth.getToken()).toBe(token);
        expect(api.calls.map((c) => c.body)).toEqual([
            { email: "avery@example.com", name: "Avery Chen", verified: true },
        ]);
    });

    it("takes any password, code or reset, naming the account from its address", async () => {
        const token = jwt({ sub: "dev|a", exp: future() });
        const api = fakeApi({ "POST /api/dev/token": { body: { token, expires_in: 900 } } });
        restore = api.restore;
        const auth = asPasswordClient(createDevAuth());
        await expect(auth.signIn({ email: "riley.park@example.com", password: "x" })).resolves.toBe(
            "signed-in",
        );
        await auth.sendCode("riley.park@example.com");
        await auth.signInWithCode({ email: "riley.park@example.com", code: "000000" });
        await auth.requestReset("riley.park@example.com");
        await expect(
            auth.resetPassword({
                email: "riley.park@example.com",
                code: "000000",
                password: "new one",
            }),
        ).resolves.toBe("signed-in");
        expect(api.calls.map((c) => c.body)).toEqual(
            Array(3).fill({ email: "riley.park@example.com", name: "Riley Park", verified: true }),
        );
    });

    it("signs in as the local Google account", async () => {
        const token = jwt({ sub: "dev|g", exp: future() });
        const api = fakeApi({ "POST /api/dev/token": { body: { token, expires_in: 900 } } });
        restore = api.restore;
        const assign = vi.fn();
        vi.stubGlobal("location", { assign, origin: window.location.origin });
        await asPasswordClient(createDevAuth()).google("/settings");
        expect(api.calls[0]?.body).toEqual({ ...DEV_GOOGLE_ACCOUNT, verified: true });
        expect(assign).toHaveBeenCalledWith("/settings");
    });

    it("the dev adapter mints an unconfirmed token for a +unverified address", async () => {
        const token = jwt({ sub: "dev|u", exp: future() });
        const api = fakeApi({ "POST /api/dev/token": { body: { token, expires_in: 900 } } });
        restore = api.restore;
        const auth = createDevAuth();
        await auth.signInAs({ email: "una+unverified@example.com", name: "Una" });
        await auth.signInAs({ email: "una@example.com", name: "Una" });
        expect(api.calls.map((c) => c.body)).toEqual([
            { email: "una+unverified@example.com", name: "Una", verified: false },
            { email: "una@example.com", name: "Una", verified: true },
        ]);
    });
});
