/* The recruiter's connections (plan 6): `GET /api/connections`. Gmail is the only one a
   recruiter connects; People Data Labs, Findymail and MillionVerifier run on Parley's own keys.
   A connection reads as its provider, status and a handle such as the Gmail address.

   These go through `request` with hand-written types, shaped to what `GET /api/connections`
   answers. */

import { request } from "./conversation";

export type Provider = "gmail" | "linkedin" | "calendar" | "findymail" | "millionverifier";
export type ConnectionStatus = "ok" | "failed";
export type Connection = { provider: Provider; status: ConnectionStatus; handle: string | null };

const PROVIDERS: readonly Provider[] = ["gmail", "linkedin", "calendar", "findymail", "millionverifier"];

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function toConnection(raw: unknown): Connection | null {
  if (!isObject(raw)) return null;
  const provider = raw.provider;
  if (!PROVIDERS.includes(provider as Provider)) return null;
  return {
    provider: provider as Provider,
    status: raw.status === "failed" ? "failed" : "ok",
    handle: typeof raw.handle === "string" && raw.handle ? raw.handle : null,
  };
}

/** Connections from a bare list or `{connections: [...]}`. */
export function toConnections(body: unknown): Connection[] {
  const rows = Array.isArray(body) ? body : isObject(body) && Array.isArray(body.connections) ? body.connections : [];
  return rows.map(toConnection).filter((c): c is Connection => c !== null);
}

export async function listConnections(): Promise<Connection[]> {
  return toConnections(await request<unknown>("GET", "/api/connections"));
}
