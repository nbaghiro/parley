/* Activity: what Parley and the recruiter did, across searches, in the recruiter's words. */

import { api, type Schema } from "./client";
import { unwrap } from "./http";

export type ActivityEntry = Schema<"ActivityEntry">;
type ActivityPage = Schema<"ActivityPage">;

export function listActivity(
    query: {
        search?: string;
        candidate?: string;
        decisions?: boolean;
        before?: string | null;
        limit?: number;
    } = {},
    signal?: AbortSignal,
): Promise<ActivityPage> {
    const { before, ...rest } = query;
    return unwrap(
        api.GET("/api/activity", {
            params: { query: before ? { ...rest, before } : rest },
            signal,
        }),
    );
}

/** Newer entries from a fresh first page in front of what's shown, without repeats. */
export function mergeNewer(
    current: readonly ActivityEntry[],
    fresh: readonly ActivityEntry[],
): ActivityEntry[] {
    const seen = new Set(current.map((e) => e.id));
    return [...fresh.filter((e) => !seen.has(e.id)), ...current];
}
