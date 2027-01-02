/* Typed API client. Paths and shapes come from schema.d.ts, generated from the API's OpenAPI
   schema with `make gen-api`. Requests go to the same origin (Vite proxies /api to the API on
   port 8031 in development) and carry the `parley_session` cookie, or with the dev adapter a
   bearer token. */

import createClient from "openapi-fetch";

import { offeredZone } from "@/lib/rules";

import { authorizedSend, send } from "./http";
import type { components, paths } from "./schema";

/** Every request names the browser's time zone; the API starts a new account in it and leaves
    an existing account's zone alone. */
function withZone(request: Request): Request {
    const zone = offeredZone();
    if (zone) request.headers.set("X-Time-Zone", zone);
    return request;
}

export const api = createClient<paths>({
    // Same origin. Without a window (a node test) the paths stay relative, so no localhost URL
    // ends up in the production bundle (make image-check looks).
    baseUrl: typeof window === "undefined" ? "" : window.location.origin,
    fetch: (request) => authorizedSend(withZone(request)),
});

/** The same client without the bearer token, for the sign-in routes that run before there is one. */
export const publicApi = createClient<paths>({
    baseUrl: typeof window === "undefined" ? "" : window.location.origin,
    fetch: (request) => send(withZone(request)),
});

/** A response shape from the API's OpenAPI schema. */
export type Schema<K extends keyof components["schemas"]> = components["schemas"][K];

export type ApiStatus =
    | { state: "checking" }
    | { state: "up" }
    | { state: "down"; reason: "not_running" | "database" | "error" };

/** Turn the outcome of GET /api/health into a status the page can show. The route answers 200
    when it can reach Postgres and 503 with `database: "unreachable"` when it can't; a 502 to 504
    without that body comes from the dev proxy when nothing listens on 8031. */
export function interpretHealth(outcome: {
    ok: boolean;
    status: number;
    body?: unknown;
}): ApiStatus {
    const body: object =
        outcome.body !== null && typeof outcome.body === "object" ? outcome.body : {};
    if (outcome.ok && "status" in body && body.status === "ok") return { state: "up" };
    if ("database" in body && body.database === "unreachable")
        return { state: "down", reason: "database" };
    if (outcome.status >= 502 && outcome.status <= 504)
        return { state: "down", reason: "not_running" };
    return { state: "down", reason: "error" };
}

export async function checkHealth(): Promise<ApiStatus> {
    try {
        const { data, error, response } = await api.GET("/api/health");
        return interpretHealth({ ok: response.ok, status: response.status, body: data ?? error });
    } catch {
        return { state: "down", reason: "not_running" };
    }
}

const DOWN_COPY: Record<Extract<ApiStatus, { state: "down" }>["reason"], string> = {
    not_running: "The API isn't running. Start it with make api, then reload.",
    database: "The API can't reach Postgres. Start it with make up, then reload.",
    error: "The API answered with an error. Check its log, then reload.",
};

export function offlineLine(status: ApiStatus): string {
    if (status.state === "checking") return "Checking the API.";
    if (status.state === "up") return "The API is answering again. Reload to continue.";
    return DOWN_COPY[status.reason];
}
