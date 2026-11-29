/* A small history router. Parley has a handful of flat routes, so matching is a table lookup
   rather than a dependency. */

import { useSyncExternalStore } from "react";

export type Route =
  | { name: "today" }
  | { name: "signin" }
  | { name: "signup" }
  | { name: "settings" }
  | { name: "rules" }
  | { name: "needs" }
  | { name: "new" }
  | { name: "search"; id: string }
  | { name: "conversation"; id: string }
  | { name: "devCards" }
  | { name: "gmailCallback" }
  | { name: "notFound" };

export type RouteName = Route["name"];

/** Routes a signed-out visitor can open. Everything else sends them to sign in. */
export const PUBLIC_ROUTES: ReadonlySet<RouteName> = new Set(["signin", "signup"]);

const STATIC: Record<string, Route> = {
  "/": { name: "today" },
  "/signin": { name: "signin" },
  "/signup": { name: "signup" },
  "/settings": { name: "settings" },
  "/rules": { name: "rules" },
  "/needs": { name: "needs" },
  "/new": { name: "new" },
  "/dev/cards": { name: "devCards" },
  // Google's consent screen comes back here (see lib/api/gmail.ts).
  "/connect/gmail": { name: "gmailCallback" },
};

export function matchRoute(pathname: string): Route {
  const path = pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;
  const fixed = STATIC[path];
  if (fixed) return fixed;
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
  if (!next || !next.startsWith("/")) return "/";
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
  return PUBLIC_ROUTES.has(matchRoute(url.pathname).name) ? "/" : path;
}

/** Where a signed-out visitor goes: sign in, remembering the page they asked for. */
export function signInPath(current: string): string {
  return current === "/" || current === "" ? "/signin" : `/signin?next=${encodeURIComponent(current)}`;
}

/** Where the gate sends this visitor, or null to render the route as asked. */
export function redirectFor(route: Route, status: "loading" | "authed" | "anon" | "offline" | "unavailable", href: string): string | null {
  // "/" is Today when signed in and the marketing page when signed out.
  if (status === "anon" && route.name === "today") return null;
  if (status === "anon" && !PUBLIC_ROUTES.has(route.name)) return signInPath(href);
  if (status === "authed" && (route.name === "signin" || route.name === "signup")) {
    return safeNext(new URL(href, "http://parley.local").searchParams.get("next"));
  }
  return null;
}

/* ---------- location store ---------- */

const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((listener) => listener());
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

export function navigate(to: string, options: { replace?: boolean } = {}): void {
  if (to === snapshot()) return;
  if (options.replace) window.history.replaceState(null, "", to);
  else window.history.pushState(null, "", to);
  emit();
}

export function useLocation(): { pathname: string; search: URLSearchParams; href: string } {
  const href = useSyncExternalStore(subscribe, snapshot, () => "/");
  const url = new URL(href, "http://parley.local");
  return { pathname: url.pathname, search: url.searchParams, href };
}
