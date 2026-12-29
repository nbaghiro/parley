import { describe, expect, it, vi } from "vitest";

import { jwt } from "@/test/jwt";
import { must } from "@/test/must";

import { TokenKeeper, expiresAt, isAlive, isFresh, readClaims } from "./token";

describe("reading a JWT", () => {
    it("reads the claims and the expiry", () => {
        const token = jwt({ sub: "u1", exp: 1_000, email: "a@x.co" });
        expect(readClaims(token)).toMatchObject({ sub: "u1", exp: 1_000 });
        expect(expiresAt(token)).toBe(1_000_000);
    });

    it("returns null for anything that isn't a JWT", () => {
        expect(readClaims("nope")).toBeNull();
        expect(readClaims("a.!!!.c")).toBeNull();
        expect(readClaims(`a.${btoa("[1]")}.c`)).toBeNull();
        expect(expiresAt(jwt({ sub: "u1" }))).toBeNull();
    });

    it("is fresh until a minute before expiry, and alive until expiry", () => {
        const token = jwt({ exp: 1_000 });
        expect(isFresh(token, 939_000)).toBe(true);
        expect(isFresh(token, 940_000)).toBe(false);
        expect(isAlive(token, 999_999)).toBe(true);
        expect(isAlive(token, 1_000_000)).toBe(false);
        expect(isFresh(jwt({}), 5)).toBe(true);
    });
});

describe("TokenKeeper", () => {
    it("reuses a fresh token and refreshes one near expiry", async () => {
        let now = 0;
        const tokens = [jwt({ exp: 900, n: 1 }), jwt({ exp: 1_800, n: 2 })];
        const fetchToken = vi.fn(() => Promise.resolve(tokens.shift() ?? null));
        const keeper = new TokenKeeper(fetchToken, () => now);
        const first = await keeper.get();
        expect(await keeper.get()).toBe(first);
        expect(fetchToken).toHaveBeenCalledTimes(1);
        now = 850_000; // 50s before the first token expires: inside the margin
        const second = await keeper.get();
        expect(second).not.toBe(first);
        expect(readClaims(must(second))).toMatchObject({ n: 2 });
        expect(fetchToken).toHaveBeenCalledTimes(2);
    });

    it("runs one refresh for concurrent callers", async () => {
        let resolve: ((value: string) => void) | undefined;
        const fetchToken = vi.fn(() => new Promise<string>((r) => (resolve = r)));
        const keeper = new TokenKeeper(fetchToken, () => 0);
        const both = Promise.all([keeper.get(), keeper.get()]);
        must(resolve)(jwt({ exp: 900 }));
        const [a, b] = await both;
        expect(a).toBe(b);
        expect(fetchToken).toHaveBeenCalledTimes(1);
    });

    it("drops an expired token and forgets on clear", async () => {
        const keeper = new TokenKeeper(
            () => Promise.resolve(jwt({ exp: 1 })),
            () => 5_000,
        );
        expect(await keeper.get()).toBeNull();
        const fresh = new TokenKeeper(
            () => Promise.resolve(null),
            () => 0,
        );
        fresh.set(jwt({ exp: 900 }));
        expect(await fresh.get()).not.toBeNull();
        fresh.clear();
        expect(await fresh.get()).toBeNull();
    });
});
