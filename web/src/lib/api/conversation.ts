/* A thread with Parley, the cards in it, their actions, uploads, and the search itself, all on
   the typed client. */

import { api, type Schema } from "./client";
import { unwrap } from "./http";
import type { paths } from "./schema";

export type Brief = Schema<"Brief">;
export type Search = Schema<"SearchOut">;
type SearchRules = Schema<"SearchRules">;
export type BriefSectionKey = Exclude<keyof Brief, "source">;
/** Who last set a brief section. */
export type Author = NonNullable<Brief["role"]["by"]>;

/** One turn in a thread. `kind` is "update" for something Parley posted on its own. */
export type Turn = Schema<"TurnOut">;

/** `{type, ref}` on a turn: what the web app asks GET /api/cards for. */
export type CardRef = Schema<"CardRef">;

/** A page of turns. Pass `before` to read older ones; null when the page reaches the start. */
type ThreadPage = Schema<"TurnPage">;

/** A card as GET /api/cards and POST /api/act return it, addressed by its key `type:ref`
    (`plan:search:0193...`), since the same row can back several card types. A card that can't
    be shown comes back as type `unavailable`. */
export type CardOut =
    paths["/api/cards"]["get"]["responses"][200]["content"]["application/json"][number];
export type CardType = CardOut["type"];
export type CardOf<T extends CardType> = Extract<CardOut, { type: T }>;

/** `plan` + `search:0193...` → `plan:search:0193...`. */
export function cardKey(type: string, ref: string): string {
    return `${type}:${ref}`;
}

export type Upload = Schema<"FileOut">;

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
    return unwrap(
        api.POST("/api/searches/{search_id}/close", { ...searchPath(id), body: { reason } }),
    );
}

/** Change the search's own rules. A key set to null goes back to the recruiter's default. */
export function setSearchRules(id: string, rules: Partial<SearchRules>): Promise<Search> {
    return unwrap(api.PATCH("/api/searches/{search_id}", { ...searchPath(id), body: { rules } }));
}

/** A page of a thread: a search's, or the Today conversation when `searchId` is null. Turns come
    oldest first; summaries the model reads are never listed. */
export function listTurns(
    searchId: string | null,
    before?: string | null,
    signal?: AbortSignal,
): Promise<ThreadPage> {
    const query: { search?: string; today?: boolean; before?: string } =
        searchId === null ? { today: true } : { search: searchId };
    if (before) query.before = before;
    return unwrap(api.GET("/api/turns", { params: { query }, signal }));
}

/** The current data for each card key (`GET /api/cards?ref=plan:search:...&ref=...`). */
export async function getCards(keys: readonly string[]): Promise<CardOut[]> {
    if (keys.length === 0) return [];
    return unwrap(api.GET("/api/cards", { params: { query: { ref: [...keys] } } }));
}

/** Run a card action (`POST /api/act {verb, ref, args}`, where ref is the card key). */
export function act(
    verb: string,
    key: string,
    args: Record<string, unknown> = {},
): Promise<CardOut> {
    return unwrap(api.POST("/api/act", { body: { verb, ref: key, args } }));
}

/** What the composer accepts, up to 10 MB each: PDFs (a job description or the profile PDF
    LinkedIn generates), plain text, and CSV (a LinkedIn Recruiter or Sales Navigator export). */
export const UPLOAD_TYPES =
    ".pdf,.txt,.text,.md,.markdown,.csv,application/pdf,text/plain,text/markdown,text/csv";
export const UPLOAD_MAX_BYTES = 10 * 1024 * 1024;

/** Why a file can't be attached, or null when it can. */
export function uploadProblem(file: { name: string; size: number; type: string }): string | null {
    const name = file.name.toLowerCase();
    const okType =
        /\.(pdf|txt|text|md|markdown|csv)$/.test(name) ||
        ["application/pdf", "text/plain", "text/markdown", "text/csv"].includes(file.type);
    if (!okType)
        return `${file.name} isn't a PDF, CSV or text file. Attach a PDF, a .csv, a .txt or a .md file.`;
    if (file.size === 0) return `${file.name} is empty.`;
    if (file.size > UPLOAD_MAX_BYTES)
        return `${file.name} is larger than 10 MB. Attach a smaller file or paste the text.`;
    return null;
}

export function uploadFile(file: File): Promise<Upload> {
    return unwrap(
        api.POST("/api/files", {
            // The schema types the file part as a string; the form sent carries the File itself.
            body: { file: file.name },
            bodySerializer: () => {
                const form = new FormData();
                form.append("file", file, file.name);
                return form;
            },
        }),
    );
}
