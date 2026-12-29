/* The person sheet's place in the URL: `?candidate=<id>` on whatever page is open, so the sheet
   opens over the thread, survives a reload, and Back closes it. The id is the person's place in
   one search; the sheet shows the person across all of them. */

import { navigate } from "@/lib/router";

const CANDIDATE_PARAM = "candidate";

/** The candidate a URL's query asks for, or null. */
export function candidateIn(search: URLSearchParams): string | null {
    const id = search.get(CANDIDATE_PARAM)?.trim() ?? "";
    return id === "" ? null : id;
}

/** `path?…` with the candidate set (or removed when `id` is null), keeping the other params. */
export function withCandidate(href: string, id: string | null): string {
    const url = new URL(href, "http://parley.local");
    if (id) url.searchParams.set(CANDIDATE_PARAM, id);
    else url.searchParams.delete(CANDIDATE_PARAM);
    const query = url.searchParams.toString();
    return `${url.pathname}${query ? `?${query}` : ""}${url.hash}`;
}

function current(): string {
    return window.location.pathname + window.location.search + window.location.hash;
}

export function openCandidate(id: string): void {
    navigate(withCandidate(current(), id));
}

/** Close the sheet. Replacing the entry keeps Back from reopening it. */
export function closeCandidate(): void {
    navigate(withCandidate(current(), null), { replace: true });
}

/** A shareable link to one person: the People page with their sheet open. */
export function personPath(candidateId: string): string {
    return `/people?${CANDIDATE_PARAM}=${encodeURIComponent(candidateId)}`;
}
