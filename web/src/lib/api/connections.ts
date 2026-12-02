/* The recruiter's connections (plan 6): `GET /api/connections`, `PUT /api/connections/{provider}
   {key}` and `DELETE /api/connections/{provider}`. M3 adds key entry for People Data Labs and
   Apollo, the two search providers that run on the recruiter's own key. Keys are sealed on the
   server and never come back; a connection reads as its provider, status and a handle such as
   "key ending 7f2a".

   These routes were written against the plan while the API side was being built, so they go
   through `request` with hand-written types until `make gen-api` includes them. */

import { request } from "./conversation";

export type Provider = "gmail" | "linkedin" | "calendar" | "pdl" | "apollo" | "findymail" | "millionverifier";
export type ConnectionStatus = "ok" | "failed";
export type Connection = { provider: Provider; status: ConnectionStatus; handle: string | null };

/** The providers whose key the recruiter enters in Settings, in the order they're shown. */
export const KEY_PROVIDERS = [
  {
    id: "pdl",
    name: "People Data Labs",
    desc: "Searches people by title, skills, company and location, and fills in a profile from a LinkedIn URL.",
    where: "Find the key in your People Data Labs dashboard.",
  },
  {
    id: "apollo",
    name: "Apollo",
    desc: "Searches people by title, company and location.",
    where: "Find the key in your Apollo account settings.",
  },
] as const satisfies readonly { id: Provider; name: string; desc: string; where: string }[];

export type KeyProvider = (typeof KEY_PROVIDERS)[number]["id"];

const PROVIDERS: readonly Provider[] = ["gmail", "linkedin", "calendar", "pdl", "apollo", "findymail", "millionverifier"];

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

/** What's wrong with a pasted key, or null when it can be sent. The provider checks it for real. */
export function keyProblem(key: string): string | null {
  const k = key.trim();
  if (!k) return "Paste the key first.";
  if (/\s/.test(k)) return "A key has no spaces. Check that only the key was copied.";
  if (k.length < 16) return "That looks too short for an API key. Check that the whole key was copied.";
  if (k.length > 256) return "That looks too long for an API key. Check that only the key was copied.";
  return null;
}

/** The line under a provider's name in Settings. */
export function connectionLine(connection: Connection | undefined): { text: string; tone: "good" | "bad" | "neutral" } {
  if (!connection) return { text: "Not connected", tone: "neutral" };
  if (connection.status === "failed") return { text: "The key stopped working. Paste a new one.", tone: "bad" };
  return { text: connection.handle ? `Connected, ${connection.handle}` : "Connected", tone: "good" };
}

export async function listConnections(): Promise<Connection[]> {
  return toConnections(await request<unknown>("GET", "/api/connections"));
}

export async function saveKey(provider: KeyProvider, key: string): Promise<Connection | null> {
  return toConnection(await request<unknown>("PUT", `/api/connections/${provider}`, { json: { key: key.trim() } }));
}

export async function removeConnection(provider: KeyProvider): Promise<void> {
  await request<unknown>("DELETE", `/api/connections/${provider}`);
}
