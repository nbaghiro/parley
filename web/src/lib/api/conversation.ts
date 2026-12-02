/* A thread with Parley, the cards in it, their actions, uploads, and the search itself. The
   search and thread routes go through the typed client. Cards and actions use `request` below,
   since card data is a union the screens read through their own guards (cards/*.ts). */

import { api, type Schema } from "./client";
import { ApiError, authorizedSend, unwrap } from "./http";

export type Brief = Schema<"Brief">;
export type Search = Schema<"SearchOut">;
export type SearchStatus = Search["status"];
export type SearchRules = Schema<"SearchRules">;
export type Pipeline = Schema<"Pipeline">;
export type NextStep = Schema<"NextStep">;
export type BriefSectionKey = Exclude<keyof Brief, "source">;
/** Who last set a brief section. */
export type Author = "you" | "parley";

/** One turn in a thread. `kind` is "update" for something Parley posted on its own. */
export type Turn = Schema<"TurnOut">;
export type Speaker = Turn["speaker"];

/** `{type, ref}` on a turn: what the web app asks GET /api/cards for. */
export type CardRef = { type: string; ref: string };

export type ThreadPage = {
  turns: Turn[];
  /** Pass as `before` to read older turns; null when this page reaches the start. */
  before: string | null;
};

/** A card as GET /api/cards and POST /api/act return it. The API addresses a card by its key,
    `type:ref` (`plan:search:0193...`), since the same row can back several card types. `data`
    holds the card's own fields. A card that can't be shown comes back as type `unavailable`. */
export type CardOut = { type: string; ref: string; key: string; data: unknown };

/** `plan` + `search:0193...` → `plan:search:0193...`. */
export function cardKey(type: string, ref: string): string {
  return `${type}:${ref}`;
}

export type Upload = { key: string; name: string; pages: number | null; text: string };

/* ---------- transport ---------- */

async function parse(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return undefined;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return text;
  }
}

function detailOf(body: unknown): unknown {
  return body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : body;
}

/** A request to a route outside schema.d.ts, with the same bearer token and errors as the rest. */
export async function request<T>(method: string, path: string, init: { json?: unknown; form?: FormData; signal?: AbortSignal } = {}): Promise<T> {
  const headers = new Headers({ Accept: "application/json" });
  let body: BodyInit | undefined;
  if (init.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(init.json);
  } else if (init.form) {
    body = init.form;
  }
  let response: Response;
  try {
    response = await authorizedSend(new Request(new URL(path, window.location.origin), { method, headers, body, signal: init.signal }));
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "network");
  }
  const parsed = await parse(response);
  if (!response.ok) {
    const retry = Number(response.headers.get("Retry-After"));
    throw new ApiError(response.status, detailOf(parsed), Number.isFinite(retry) && retry > 0 ? retry : undefined);
  }
  return parsed as T;
}

/* ---------- normalising ---------- */

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Cards from GET /api/cards: a list, `{cards: [...]}`, or a map keyed by card key. */
export function toCards(body: unknown): CardOut[] {
  let rows: unknown[] = [];
  if (Array.isArray(body)) rows = body;
  else if (isObject(body) && Array.isArray(body.cards)) rows = body.cards;
  else if (isObject(body)) rows = Object.entries(body).map(([key, card]) => (isObject(card) ? { key, ...card } : null));
  return rows.filter(isObject).flatMap((row) => (typeof row.ref === "string" || typeof row.key === "string" ? [toCard(row)] : []));
}

/** One card, whether its fields sit under `data` or beside `type`, `ref` and `key`. */
export function toCard(body: unknown): CardOut {
  if (!isObject(body)) throw new ApiError(500, "The card came back in a shape Parley doesn't know.");
  const { type, ref, key, data } = body;
  const resolvedType = typeof type === "string" ? type : typeof key === "string" ? key.split(":")[0]! : "";
  const resolvedRef =
    typeof ref === "string" ? ref : typeof key === "string" && key.startsWith(`${resolvedType}:`) ? key.slice(resolvedType.length + 1) : "";
  const resolvedKey = typeof key === "string" && key ? key : cardKey(resolvedType, resolvedRef);
  return { type: resolvedType, ref: resolvedRef, key: resolvedKey, data: data !== undefined ? data : body };
}

/* ---------- searches ---------- */

const searchPath = (id: string) => ({ params: { path: { search_id: id } } });

export function getSearch(id: string): Promise<Search> {
  return unwrap(api.GET("/api/searches/{search_id}", searchPath(id)));
}

export function createSearch(title?: string): Promise<Search> {
  return unwrap(api.POST("/api/searches", { body: { title: title ?? null } }));
}

export function startSearch(id: string): Promise<Search> {
  return unwrap(api.POST("/api/searches/{search_id}/start", searchPath(id)));
}

export function pauseSearch(id: string): Promise<Search> {
  return unwrap(api.POST("/api/searches/{search_id}/pause", searchPath(id)));
}

export function resumeSearch(id: string): Promise<Search> {
  return unwrap(api.POST("/api/searches/{search_id}/resume", searchPath(id)));
}

export function closeSearch(id: string, reason: "filled" | "cancelled"): Promise<Search> {
  return unwrap(api.POST("/api/searches/{search_id}/close", { ...searchPath(id), body: { reason } }));
}

/** Change the search's own rules. A key set to null goes back to the recruiter's default. */
export function setSearchRules(id: string, rules: Partial<Record<keyof SearchRules, unknown>>): Promise<Search> {
  return unwrap(api.PATCH("/api/searches/{search_id}", { ...searchPath(id), body: { rules } }));
}

/* ---------- thread, cards, actions, files ---------- */

/** A page of a thread: a search's, or the Today conversation when `searchId` is null. Turns come
    oldest first; summaries the model reads are never listed. */
export async function listTurns(searchId: string | null, before?: string | null, signal?: AbortSignal): Promise<ThreadPage> {
  const query: { search?: string; today?: boolean; before?: string } = searchId === null ? { today: true } : { search: searchId };
  if (before) query.before = before;
  const page = await unwrap(api.GET("/api/turns", { params: { query }, signal }));
  return { turns: page.turns, before: page.before };
}

/** The current data for each card key (`GET /api/cards?ref=plan:search:...&ref=...`). */
export async function getCards(keys: readonly string[]): Promise<CardOut[]> {
  if (keys.length === 0) return [];
  const query = new URLSearchParams();
  for (const key of keys) query.append("ref", key);
  return toCards(await request<unknown>("GET", `/api/cards?${query}`));
}

/** Run a card action (`POST /api/act {verb, ref, args}`, where ref is the card key). */
export async function act(verb: string, key: string, args: Record<string, unknown> = {}): Promise<CardOut> {
  return toCard(await request<unknown>("POST", "/api/act", { json: { verb, ref: key, args } }));
}

/** What the composer accepts, up to 10 MB each: PDFs (a job description or the profile PDF
    LinkedIn generates), plain text, and CSV (a LinkedIn Recruiter or Sales Navigator export). */
export const UPLOAD_TYPES = ".pdf,.txt,.text,.md,.markdown,.csv,application/pdf,text/plain,text/markdown,text/csv";
export const UPLOAD_MAX_BYTES = 10 * 1024 * 1024;

/** Why a file can't be attached, or null when it can. */
export function uploadProblem(file: { name: string; size: number; type: string }): string | null {
  const name = file.name.toLowerCase();
  const okType = /\.(pdf|txt|text|md|markdown|csv)$/.test(name) || ["application/pdf", "text/plain", "text/markdown", "text/csv"].includes(file.type);
  if (!okType) return `${file.name} isn't a PDF, CSV or text file. Attach a PDF, a .csv, a .txt or a .md file.`;
  if (file.size === 0) return `${file.name} is empty.`;
  if (file.size > UPLOAD_MAX_BYTES) return `${file.name} is larger than 10 MB. Attach a smaller file or paste the text.`;
  return null;
}

export async function uploadFile(file: File): Promise<Upload> {
  const form = new FormData();
  form.append("file", file, file.name);
  const body = await request<Partial<Upload>>("POST", "/api/files", { form });
  return {
    key: String(body.key ?? ""),
    name: body.name ?? file.name,
    pages: typeof body.pages === "number" ? body.pages : null,
    text: body.text ?? "",
  };
}
