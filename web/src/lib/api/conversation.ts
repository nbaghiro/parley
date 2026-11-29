/* The M2 routes: a search's thread, cards and their actions, uploads, and the search itself
   (plan section 6). The search routes are in schema.d.ts and go through the typed client. The
   thread, card, act and file routes were written against the shapes in the plan while the API
   side was being built, so they use `request` below with hand-written types; once `make gen-api`
   includes them they can move onto the typed client like the rest. */

import { api, type Schema } from "./client";
import { ApiError, authorizedSend, unwrap } from "./http";

export type Brief = Schema<"Brief">;
export type Search = Schema<"SearchOut">;
export type SearchStatus = Search["status"];
export type BriefSectionKey = Exclude<keyof Brief, "source">;
export type Author = "user" | "planner";

export type Speaker = "user" | "planner" | "sourcer" | "writer" | "candidate";
export type Channel = "chat" | "email" | "linkedin";

/** `{type, ref}` on a message: what the web app asks GET /api/cards for. */
export type CardRef = { type: string; ref: string };

export type Message = {
  id: string;
  search_id: string | null;
  candidate_id?: string | null;
  channel: Channel;
  speaker: Speaker;
  subject?: string | null;
  body: string;
  cards: CardRef[];
  status?: string | null;
  intent?: string | null;
  due_at?: string | null;
  sent_at?: string | null;
  created_at: string;
};

export type ThreadPage = {
  messages: Message[];
  /** Pass as `before` to read older messages; null when this page reaches the start. */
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

/** A thread page, whether the API answers with a bare list or `{messages|items, before|next}`.
    Messages come back oldest first. */
export function toThreadPage(body: unknown): ThreadPage {
  let rows: unknown[] = [];
  let before: string | null = null;
  if (Array.isArray(body)) rows = body;
  else if (isObject(body)) {
    const list = body.messages ?? body.items;
    rows = Array.isArray(list) ? list : [];
    const cursor = body.before ?? body.next ?? body.cursor;
    before = typeof cursor === "string" && cursor ? cursor : null;
  }
  const messages = rows.filter(isObject).map((row) => {
    const cards = Array.isArray(row.cards) ? row.cards.filter(isObject) : [];
    return {
      ...(row as unknown as Message),
      body: typeof row.body === "string" ? row.body : "",
      cards: cards
        .filter((c) => typeof c.type === "string" && typeof c.ref === "string")
        .map((c) => ({ type: c.type as string, ref: c.ref as string })),
    };
  });
  messages.sort((a, b) => (a.created_at < b.created_at ? -1 : a.created_at > b.created_at ? 1 : 0));
  return { messages, before };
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

/* ---------- searches (typed) ---------- */

export function getSearch(id: string): Promise<Search> {
  return unwrap(api.GET("/api/searches/{search_id}", { params: { path: { search_id: id } } }));
}

export function createSearch(title?: string): Promise<Search> {
  return unwrap(api.POST("/api/searches", { body: { title: title ?? null } }));
}

export function setSearchStatus(id: string, status: SearchStatus): Promise<Search> {
  return unwrap(api.PATCH("/api/searches/{search_id}", { params: { path: { search_id: id } }, body: { status } }));
}

/* ---------- thread, cards, actions, files ---------- */

/** A thread page: a search's conversation, or the Today conversation when `searchId` is null
    (`GET /api/messages?today=1`, the chat messages that belong to no search). */
export async function listMessages(searchId: string | null, before?: string | null, signal?: AbortSignal): Promise<ThreadPage> {
  const query = new URLSearchParams(searchId === null ? { today: "1" } : { search: searchId });
  if (before) query.set("before", before);
  return toThreadPage(await request<unknown>("GET", `/api/messages?${query}`, { signal }));
}

/** A candidate's email and LinkedIn history, oldest first (`GET /api/messages?candidate={id}`). */
export async function listCandidateMessages(candidateId: string, signal?: AbortSignal): Promise<Message[]> {
  const query = new URLSearchParams({ candidate: candidateId });
  return toThreadPage(await request<unknown>("GET", `/api/messages?${query}`, { signal })).messages;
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
