import { afterEach, describe, expect, it, vi } from "vitest";

import {
    matchRoute,
    navigate,
    redirectFor,
    reloadForNewDeploy,
    safeNext,
    signInPath,
} from "./router";

afterEach(() => {
    window.history.replaceState(null, "", "/");
});

describe("matchRoute", () => {
    it("matches the fixed routes, with or without a trailing slash", () => {
        expect(matchRoute("/")).toEqual({ name: "today" });
        expect(matchRoute("/settings")).toEqual({ name: "settings" });
        expect(matchRoute("/settings/")).toEqual({ name: "settings" });
    });

    it("matches the public site's pages", () => {
        expect(matchRoute("/home")).toEqual({ name: "home" });
    });

    it("sends old /v2 links to the same page without the prefix", () => {
        expect(matchRoute("/v2")).toEqual({ name: "moved", to: "/" });
        expect(matchRoute("/v2/")).toEqual({ name: "moved", to: "/" });
        expect(matchRoute("/v2/pricing")).toEqual({ name: "moved", to: "/pricing" });
        expect(matchRoute("/v2/searches/s1")).toEqual({ name: "moved", to: "/searches/s1" });
        expect(matchRoute("/v2x")).toEqual({ name: "notFound" });
        expect(
            redirectFor({ name: "moved", to: "/signin" }, "anon", "/v2/signin?next=%2Fneeds#x"),
        ).toBe("/signin?next=%2Fneeds#x");
    });

    it("reads a search id", () => {
        expect(matchRoute("/searches/0193a%2Fb")).toEqual({ name: "search", id: "0193a/b" });
    });

    it("reads a candidate's conversation", () => {
        expect(matchRoute("/candidates/c1")).toEqual({ name: "conversation", id: "c1" });
        expect(matchRoute("/candidates/c1/")).toEqual({ name: "conversation", id: "c1" });
        expect(matchRoute("/candidates/a/b")).toEqual({ name: "notFound" });
    });

    it("falls back to not found", () => {
        expect(matchRoute("/nope")).toEqual({ name: "notFound" });
        // Neon Auth owns verification and passwords, so the old link pages are gone.
        expect(matchRoute("/verify")).toEqual({ name: "notFound" });
        expect(matchRoute("/reset")).toEqual({ name: "notFound" });
        expect(matchRoute("/searches/a/b")).toEqual({ name: "notFound" });
    });
});

describe("safeNext", () => {
    it("allows in-app paths", () => {
        expect(safeNext("/settings")).toBe("/settings");
        expect(safeNext("/searches/abc?x=1")).toBe("/searches/abc?x=1");
    });

    it("refuses other sites and auth pages", () => {
        expect(safeNext("https://evil.example")).toBe("/");
        expect(safeNext("//evil.example")).toBe("/");
        expect(safeNext("/\\evil.example")).toBe("/");
        expect(safeNext("/signin")).toBe("/");
        expect(safeNext("/reset-password")).toBe("/");
        expect(safeNext("/pricing")).toBe("/pricing");
        expect(safeNext(null)).toBe("/");
    });

    it("resolves before checking, so stripped tabs and newlines can't make a protocol-relative path", () => {
        for (const crafted of [
            "/\t/evil.com",
            "/\n/evil.com",
            "/\r/evil.com",
            "/\t\\evil.com",
            "/%09/evil.com",
        ]) {
            const next = safeNext(crafted);
            expect(new URL(next, window.location.origin).origin).toBe(window.location.origin);
        }
        expect(safeNext("/\t/evil.com")).toBe("/");
        expect(safeNext("/\n/evil.com")).toBe("/");
        // Percent-encoded, the tab stays in the path, so this is an in-app path that matches nothing.
        expect(safeNext("/%09/evil.com")).toBe("/%09/evil.com");
    });

    it("returns the normalised path, not the raw input", () => {
        expect(safeNext("/sett\tings")).toBe("/settings");
        expect(safeNext("/searches/abc?x=1#top")).toBe("/searches/abc?x=1#top");
        expect(safeNext("/sign\nin")).toBe("/");
    });

    it("always stays on the app's own origin", () => {
        const tries = [
            "/",
            "/settings",
            "/\\\\evil.com",
            "/\t\t//evil.com",
            "/.//evil.com",
            "/..//evil.com",
            "/a/../../evil.com",
        ];
        for (const crafted of tries) {
            expect(new URL(safeNext(crafted), window.location.origin).origin).toBe(
                window.location.origin,
            );
        }
    });
});

describe("signInPath and redirectFor", () => {
    it("remembers where the visitor was going", () => {
        expect(signInPath("/")).toBe("/signin");
        expect(signInPath("/settings")).toBe("/signin?next=%2Fsettings");
    });

    it("sends signed-out visitors to sign in and signed-in ones away from it", () => {
        expect(redirectFor({ name: "settings" }, "anon", "/settings")).toBe(
            "/signin?next=%2Fsettings",
        );
        expect(redirectFor({ name: "signin" }, "anon", "/signin")).toBeNull();
        expect(redirectFor({ name: "today" }, "anon", "/")).toBeNull();
        expect(redirectFor({ name: "signin" }, "authed", "/signin?next=%2Fsettings")).toBe(
            "/settings",
        );
        expect(
            redirectFor({ name: "signup" }, "authed", "/signup?next=https%3A%2F%2Fevil.example"),
        ).toBe("/");
        expect(redirectFor({ name: "signin" }, "authed", "/signin")).toBe("/");
        expect(redirectFor({ name: "today" }, "loading", "/")).toBeNull();
        expect(redirectFor({ name: "today" }, "offline", "/")).toBeNull();
    });
});

describe("navigate", () => {
    it("pushes and replaces history entries", () => {
        const before = window.history.length;
        navigate("/settings");
        expect(window.location.pathname).toBe("/settings");
        expect(window.history.length).toBe(before + 1);
        navigate("/rules", { replace: true });
        expect(window.location.pathname).toBe("/rules");
        expect(window.history.length).toBe(before + 1);
    });
});

describe("scrolling on navigation", () => {
    it("starts a new page at the top", async () => {
        document.documentElement.scrollTop = 900;
        navigate("/pricing");
        await new Promise((r) =>
            requestAnimationFrame(() => {
                r(null);
            }),
        );
        expect(document.documentElement.scrollTop).toBe(0);
    });

    it("goes to the anchor when the link has one", async () => {
        const target = document.createElement("section");
        target.id = "candidates";
        const scroll = vi.fn();
        target.scrollIntoView = scroll;
        document.body.append(target);
        navigate("/privacy#candidates");
        await new Promise((r) =>
            requestAnimationFrame(() => {
                r(null);
            }),
        );
        expect(scroll).toHaveBeenCalled();
        target.remove();
    });

    it("leaves the scroll alone when only the query changes", async () => {
        navigate("/searches/a");
        await new Promise((r) =>
            requestAnimationFrame(() => {
                r(null);
            }),
        );
        document.documentElement.scrollTop = 400;
        navigate("/searches/a?view=people", { replace: true });
        await new Promise((r) =>
            requestAnimationFrame(() => {
                r(null);
            }),
        );
        expect(document.documentElement.scrollTop).toBe(400);
    });
});

describe("reloadForNewDeploy", () => {
    it("reloads the page once for a chunk a deploy removed, then lets a second failure through", () => {
        sessionStorage.clear();
        const reload = vi.fn();
        const first = new Event("vite:preloadError", { cancelable: true });
        reloadForNewDeploy(first, sessionStorage, reload);
        expect(reload).toHaveBeenCalledTimes(1);
        expect(first.defaultPrevented).toBe(true);
        const again = new Event("vite:preloadError", { cancelable: true });
        reloadForNewDeploy(again, sessionStorage, reload);
        expect(reload).toHaveBeenCalledTimes(1);
        expect(again.defaultPrevented).toBe(false);
    });
});
