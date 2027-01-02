/* A small history router. Parley has a handful of flat routes, so matching is a table lookup
   rather than a dependency. */

import { useSyncExternalStore } from "react";

import type { SessionStatus } from "@/lib/session";

export type Route =
    | { name: "today" }
    | { name: "home" }
    | { name: "moved"; to: string }
    | { name: "signin" }
    | { name: "signup" }
    | { name: "reset" }
    | { name: "settings" }
    | { name: "rules" }
    | { name: "needs" }
    | { name: "people" }
    | { name: "activity" }
    | { name: "new" }
    | { name: "search"; id: string }
    | { name: "conversation"; id: string }
    | { name: "gmailCallback" }
    | { name: "pricing" }
    | { name: "how" }
    | { name: "security" }
    | { name: "privacy" }
    | { name: "terms" }
    | { name: "contact" }
    | { name: "videos" }
    | { name: "notFound" };

export type RouteName = Route["name"];

/** The public site's pages, open to everyone whether signed in or not. */
export const SITE_ROUTES: ReadonlySet<RouteName> = new Set([
    "home",
    "pricing",
    "how",
    "security",
    "privacy",
    "terms",
    "contact",
]);

/** Routes a signed-out visitor can open. Everything else sends them to sign in. /videos is a
    hidden page of product videos, not linked from the site. */
export const PUBLIC_ROUTES: ReadonlySet<RouteName> = new Set([
    "signin",
    "signup",
    "reset",
    "videos",
    ...SITE_ROUTES,
]);

const STATIC: Record<string, Route> = {
    "/": { name: "today" },
    // The home page for anyone, signed in or not. "/" is Today once signed in, so the app's logo
    // links here to reach the site.
    "/home": { name: "home" },
    "/signin": { name: "signin" },
    "/signup": { name: "signup" },
    "/reset-password": { name: "reset" },
    "/settings": { name: "settings" },
    "/rules": { name: "rules" },
    "/needs": { name: "needs" },
    "/people": { name: "people" },
    "/activity": { name: "activity" },
    "/new": { name: "new" },
    "/pricing": { name: "pricing" },
    "/how-it-works": { name: "how" },
    "/security": { name: "security" },
    "/privacy": { name: "privacy" },
    "/terms": { name: "terms" },
    "/contact": { name: "contact" },
    "/videos": { name: "videos" },
    // Google's consent screen comes back here (see lib/api/gmail.ts).
    "/connect/gmail": { name: "gmailCallback" },
};

export function matchRoute(pathname: string): Route {
    const path = pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;
    const fixed = STATIC[path];
    if (fixed) return fixed;
    // The design preview that lived under /v2 is now the product itself: old /v2 links go to the
    // same page without the prefix.
    if (path === "/v2" || path.startsWith("/v2/"))
        return { name: "moved", to: path === "/v2" ? "/" : path.slice(3) };
    const search = /^\/searches\/([^/]+)$/.exec(path);
    if (search?.[1]) return { name: "search", id: decodeURIComponent(search[1]) };
    const candidate = /^\/candidates\/([^/]+)$/.exec(path);
    if (candidate?.[1]) return { name: "conversation", id: decodeURIComponent(candidate[1]) };
    return { name: "notFound" };
}

/** Only same-site paths are followed after sign-in, so a crafted ?next= can't send anyone away.
    The value is resolved the way the browser will resolve it (the URL parser drops tabs and
    newlines, so "/\t/evil.com" is really "//evil.com") and only the normalised path, query and
    hash of a same-origin result come back, never the raw input. */
export function safeNext(next: string | null | undefined): string {
    if (!next?.startsWith("/")) return "/";
    const origin = window.location.origin;
    let url: URL;
    try {
        url = new URL(next, origin);
    } catch {
        return "/";
    }
    if (url.origin !== origin) return "/";
    const path = url.pathname + url.search + url.hash;
    // A path that still reads as protocol-relative would leave the site if used as a base again.
    if (path.startsWith("//") || path.startsWith("/\\")) return "/";
    const name = matchRoute(url.pathname).name;
    return name === "signin" || name === "signup" || name === "reset" ? "/" : path;
}

/** Where a signed-out visitor goes: sign in, remembering the page they asked for. */
export function signInPath(current: string): string {
    return current === "/" || current === ""
        ? "/signin"
        : `/signin?next=${encodeURIComponent(current)}`;
}

/** Where the gate sends this visitor, or null to render the route as asked. */
export function redirectFor(route: Route, status: SessionStatus, href: string): string | null {
    if (route.name === "moved") {
        const url = new URL(href, "http://parley.local");
        return route.to + url.search + url.hash;
    }
    // "/" is Today when signed in and the marketing page when signed out.
    if (status === "anon" && route.name === "today") return null;
    if (status === "anon" && !PUBLIC_ROUTES.has(route.name)) return signInPath(href);
    if (status === "authed" && (route.name === "signin" || route.name === "signup")) {
        return safeNext(new URL(href, "http://parley.local").searchParams.get("next"));
    }
    return null;
}

const listeners = new Set<() => void>();

function emit(): void {
    listeners.forEach((listener) => {
        listener();
    });
}

function subscribe(listener: () => void): () => void {
    listeners.add(listener);
    window.addEventListener("popstate", listener);
    return () => {
        listeners.delete(listener);
        window.removeEventListener("popstate", listener);
    };
}

function snapshot(): string {
    return window.location.pathname + window.location.search;
}

type LeaveGuard = (leave: () => void) => void;

let leaveGuard: LeaveGuard | null = null;

/** While a page has unsaved edits, leaving it for another page (a link, Connect Gmail) goes
    through `guard`, which calls `leave` once the recruiter agrees. Answers the release. */
export function guardLeaving(guard: LeaveGuard): () => void {
    leaveGuard = guard;
    return () => {
        if (leaveGuard === guard) leaveGuard = null;
    };
}

/** Runs `action`, which leaves the page, once any guard on it agrees. */
export function leaveThen(action: () => void): void {
    if (leaveGuard) leaveGuard(action);
    else action();
}

export function navigate(to: string, options: { replace?: boolean } = {}): void {
    if (to === snapshot()) return;
    const from = window.location.pathname;
    // Redirects (replace) are the app's own, such as a sign-out, and aren't asked about.
    if (!options.replace && new URL(to, window.location.href).pathname !== from) {
        leaveThen(() => {
            go(to, from, options);
        });
        return;
    }
    go(to, from, options);
}

function go(to: string, from: string, options: { replace?: boolean }): void {
    if (options.replace) window.history.replaceState(null, "", to);
    else window.history.pushState(null, "", to);
    emit();
    const url = new URL(to, window.location.href);
    if (url.pathname !== from || (url.hash && !options.replace))
        scrollForNewPage(url.hash.slice(1));
}

/** A new page starts at the top, or at its #anchor, the way a full page load would. Runs after
    the next paint so the new page is there to scroll. Back and forward keep the browser's own
    scroll restoration. */
function scrollForNewPage(anchor: string): void {
    requestAnimationFrame(() => {
        const target = anchor ? document.getElementById(decodeURIComponent(anchor)) : null;
        if (target) {
            target.scrollIntoView();
            return;
        }
        document.documentElement.scrollTop = 0;
        document.body.scrollTop = 0;
    });
}

export function useLocation(): { pathname: string; search: URLSearchParams; href: string } {
    const href = useSyncExternalStore(subscribe, snapshot, () => "/");
    const url = new URL(href, "http://parley.local");
    return { pathname: url.pathname, search: url.searchParams, href };
}

const RELOADED_KEY = "parley.reloaded-for-deploy";

/** A tab opened before a deploy asks for chunks the deploy removed (the static site answers
    404), and Vite fires `vite:preloadError`. This reloads the page once to pick up the new
    build, and lets the error through when a reload in the last minute didn't help. */
export function reloadForNewDeploy(
    event: Event,
    storage: Storage = sessionStorage,
    reload: () => void = () => {
        window.location.reload();
    },
): void {
    const last = Number(storage.getItem(RELOADED_KEY) ?? 0);
    if (Date.now() - last < 60_000) return;
    storage.setItem(RELOADED_KEY, String(Date.now()));
    event.preventDefault();
    reload();
}
