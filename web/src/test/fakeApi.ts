/* A fake API for component tests: a table of "METHOD /path" handlers behind setFetcher, plus a
   log of the requests made. Unknown routes answer 404 so a missing stub is loud. It sits
   under the typed client, so tests exercise the same openapi-fetch calls the app makes. */

import type { Me } from "@/lib/api/endpoints";
import { setFetcher } from "@/lib/api/http";
import { defaultRules } from "@/lib/rules";

export type FakeReply = {
  status?: number;
  body?: unknown;
  headers?: Record<string, string>;
  /** Sent as it is instead of JSON, for the event stream. */
  raw?: string;
};
export type FakeHandler = (body: unknown, url: URL) => FakeReply | Promise<FakeReply>;
export type FakeCall = { method: string; path: string; url: string; body: unknown; headers: Record<string, string> };

export function fakeApi(routes: Record<string, FakeHandler | FakeReply>) {
  const calls: FakeCall[] = [];
  const restore = setFetcher(async (request) => {
    const url = new URL(request.url);
    const method = request.method.toUpperCase();
    const text = await request.text();
    let body: unknown = undefined;
    if (text) {
      try {
        body = JSON.parse(text) as unknown;
      } catch {
        body = text; // multipart uploads
      }
    }
    calls.push({ method, path: url.pathname, url: url.pathname + url.search, body, headers: Object.fromEntries(request.headers.entries()) });
    const route = routes[`${method} ${url.pathname}`];
    if (!route) return new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 });
    const reply = typeof route === "function" ? await route(body, url) : route;
    const status = reply.status ?? 200;
    if (reply.raw !== undefined) {
      return new Response(reply.raw, { status, headers: { "Content-Type": "text/event-stream", ...(reply.headers ?? {}) } });
    }
    const payload = reply.body === undefined || status === 204 ? null : JSON.stringify(reply.body);
    return new Response(payload, {
      status,
      headers: { "Content-Type": "application/json", ...(reply.headers ?? {}) },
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
    plan: "trial",
    trial_ends_at: "2026-12-11T10:00:00Z",
  },
  rules: defaultRules("Avery Chen", "America/Toronto"),
  connections: [],
};
