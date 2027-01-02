/* The never-contact list: people Parley never contacts, in any search. An unsubscribe, a bounce
   or a spam complaint adds someone, and the recruiter can add an email address or a LinkedIn
   profile by hand. Only entries the recruiter added can be lifted: lifting the others would
   contact someone who asked not to be. */

import { api, type Schema } from "./client";
import { unwrap, unwrapEmpty } from "./http";

type Reason = Schema<"NeverContactOut">["reason"];
export interface Entry {
    id: string;
    name: string;
    value: string;
    reason: Reason;
    since: string | null;
}

export function toEntry(row: Schema<"NeverContactOut">): Entry {
    return {
        id: row.person_id,
        name: row.name,
        value: row.email ?? row.linkedin ?? row.name,
        reason: row.reason,
        since: row.since || null,
    };
}

export const REASON_LABELS: Record<Reason, string> = {
    opted_out: "Unsubscribed",
    bounced: "Bounced",
    complained: "Marked as spam",
    by_you: "Added by you",
};

/** Only rows the recruiter added can be lifted. */
export function canRemove(entry: Pick<Entry, "reason">): boolean {
    return entry.reason === "by_you";
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** An email address (lowercased) or a LinkedIn profile URL (https, no query), or null. */
export function normaliseEntry(value: string): string | null {
    const v = value.trim();
    if (!v) return null;
    if (EMAIL.test(v)) return v.toLowerCase();
    const withScheme = /^[a-z]+:\/\//i.test(v) ? v : `https://${v}`;
    try {
        const url = new URL(withScheme);
        const host = url.hostname.toLowerCase();
        if (
            (host === "linkedin.com" || host.endsWith(".linkedin.com")) &&
            /^\/in\/[^/]+/.test(url.pathname)
        ) {
            return `https://www.linkedin.com${url.pathname.replace(/\/+$/, "")}`;
        }
    } catch {
        return null;
    }
    return null;
}

/** What's wrong with a value before it's sent, or null. */
export function entryProblem(
    value: string,
    existing: readonly Pick<Entry, "value">[] = [],
): string | null {
    if (!value.trim()) return "Enter an email address or a LinkedIn profile URL.";
    const normal = normaliseEntry(value);
    if (!normal)
        return "That isn't an email address or a LinkedIn profile URL (linkedin.com/in/...).";
    if (existing.some((e) => e.value.toLowerCase() === normal.toLowerCase()))
        return "That's already on the list.";
    return null;
}

export async function listNeverContact(): Promise<Entry[]> {
    return (await unwrap(api.GET("/api/never-contact"))).map(toEntry);
}

export async function addNeverContact(value: string): Promise<Entry> {
    const normal = normaliseEntry(value) ?? value.trim();
    return toEntry(await unwrap(api.POST("/api/never-contact", { body: { value: normal } })));
}

export async function removeNeverContact(personId: string): Promise<void> {
    await unwrapEmpty(
        api.DELETE("/api/never-contact/{person_id}", { params: { path: { person_id: personId } } }),
    );
}
