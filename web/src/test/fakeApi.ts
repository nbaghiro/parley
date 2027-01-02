/* A fake API for component tests: a table of "METHOD /path" handlers behind setFetcher, plus a
   log of the requests made. Unknown routes answer 404 so a missing stub is loud. It sits
   under the typed client, so tests exercise the same openapi-fetch calls the app makes.

   Each route is typed from the generated schema by the path it names: a 2xx reply carries the
   operation's response body and a handler gets its request body. */

import type { Me } from "@/lib/api/endpoints";
import { setFetcher } from "@/lib/api/http";
import type { paths } from "@/lib/api/schema";
import { fixtureRules } from "@/test/cards";

type Method = "get" | "put" | "post" | "delete" | "patch";
type Slashes<S extends string, N extends 0[] = []> = S extends `${string}/${infer Rest}`
    ? Slashes<Rest, [...N, 0]>
    : N["length"];
type Pattern<P extends string> = P extends `${infer Head}{${string}}${infer Tail}`
    ? `${Head}${string}${Pattern<Tail>}`
    : P;

type Operations = {
    [P in Extract<keyof paths, string>]: {
        [M in Method]: [paths[P][M]] extends [undefined]
            ? never
            : { key: `${Uppercase<M>} ${Pattern<P>}`; slashes: Slashes<P>; op: paths[P][M] };
    }[Method];
}[Extract<keyof paths, string>];

/** The operation a concrete "METHOD /path" names: the template it fills, segment for segment. */
type OperationOf<K extends string> = Operations extends infer O
    ? O extends { key: infer Key; slashes: infer N; op: infer Op }
        ? K extends Key
            ? Slashes<K> extends N
                ? Op
                : never
            : never
        : never
    : never;

type JsonOf<R> = R extends { content: { "application/json": infer B } } ? B : never;
type SuccessOf<Op> = Op extends { responses: infer R }
    ? JsonOf<R[(200 | 201 | 202) & keyof R]>
    : never;
type RequestOf<Op> = Op extends { requestBody?: infer B }
    ? [NonNullable<B>] extends [never]
        ? undefined
        : NonNullable<B> extends { content: { "application/json": infer J } }
          ? J
          : string
    : undefined;

type Headers = Record<string, string>;
type ErrorStatus = 400 | 401 | 403 | 404 | 409 | 410 | 422 | 429 | 500 | 502 | 503;
interface Failure {
    status: ErrorStatus;
    body?: unknown;
    headers?: Headers;
}

/** An error reply, which any route may answer. */
export function failure(status: ErrorStatus, body?: unknown, headers?: Headers): Failure {
    return { status, body, headers };
}

/** What a route answers: the operation's 2xx body, no body, an error (with whatever body the
    test needs), raw text for the event stream, or a 200 whose body is off the schema on
    purpose, to check how the app copes with one. */
export type FakeReply<K extends string> =
    | { status?: 200 | 201 | 202; body: SuccessOf<OperationOf<K>>; headers?: Headers }
    | { status: 204; headers?: Headers }
    | Failure
    | { status?: 200; raw: string; headers?: Headers }
    | { status?: 200; offSchema: unknown; headers?: Headers };
export type FakeHandler<K extends string> = (
    body: RequestOf<OperationOf<K>>,
    url: URL,
) => FakeReply<K> | Promise<FakeReply<K>>;
export type FakeRoute<K extends string> = FakeHandler<K> | FakeReply<K>;
type FakeRoutes<R> = { [K in keyof R]: K extends string ? FakeRoute<K> : never };
export interface FakeCall {
    method: string;
    path: string;
    url: string;
    body: unknown;
    headers: Record<string, string>;
}

interface Reply {
    status?: number;
    body?: unknown;
    raw?: string;
    offSchema?: unknown;
    headers?: Headers;
}
/* A route once its key has been checked: the handler's own body type is behind it, so the
   parameter is compared both ways (a method signature) rather than narrowed to `never`. */
type Answer = { handle(body: unknown, url: URL): Reply | Promise<Reply> }["handle"];

/** A table of routes, checked against the schema where it's written. */
export type FakeTable = ReadonlyMap<string, Answer | Reply>;

export function routes<R>(table: FakeRoutes<R>): FakeTable {
    return new Map(Object.entries<Answer | Reply>(table));
}

/** Installs the routes; a later table's route replaces an earlier one's. */
export function fakeApi<R>(first: FakeRoutes<R>, ...more: FakeTable[]) {
    const table = new Map([...routes(first), ...more.flatMap((t) => [...t])]);
    const calls: FakeCall[] = [];
    const restore = setFetcher(async (request) => {
        const url = new URL(request.url);
        const method = request.method.toUpperCase();
        const text = await request.text();
        let body: unknown = undefined;
        if (text) {
            try {
                body = JSON.parse(text);
            } catch {
                body = text; // multipart uploads
            }
        }
        calls.push({
            method,
            path: url.pathname,
            url: url.pathname + url.search,
            body,
            headers: Object.fromEntries(request.headers.entries()),
        });
        const route = table.get(`${method} ${url.pathname}`);
        if (!route) return new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 });
        const reply = typeof route === "function" ? await route(body, url) : route;
        const status = reply.status ?? 200;
        if (reply.raw !== undefined) {
            return new Response(reply.raw, {
                status,
                headers: { "Content-Type": "text/event-stream", ...reply.headers },
            });
        }
        const sent = reply.offSchema ?? reply.body;
        const payload = sent === undefined || status === 204 ? null : JSON.stringify(sent);
        return new Response(payload, {
            status,
            headers: { "Content-Type": "application/json", ...reply.headers },
        });
    });
    return { calls, restore };
}

export const AVERY: Me = {
    user: {
        id: "u1",
        email: "avery@northwind.example",
        name: "Avery Chen",
        image: null,
        created_at: "2026-11-27T10:00:00Z",
        paused_at: null,
        paused_by: null,
        billing: {
            plan: "trial",
            trial_ends_at: "2099-12-11T10:00:00Z",
            paid_until: null,
            cancels_at: null,
            payment_failed: false,
            first_payment_due: false,
            last_refund: null,
        },
    },
    rules: fixtureRules(),
    connections: [],
};
