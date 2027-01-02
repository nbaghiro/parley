/* Today (product.md, Screens and Decisions): the page opens on the centered prompt with the morning
   summary and what needs the recruiter, and turns into the Today conversation once they send
   something.

   What the page opens on comes from `GET /api/today`, which works out the day, the morning
   summary and whether the recruiter has written in the Today conversation today in the
   recruiter's own time zone (`rules.quiet_hours.tz`), the same way the brief job does. The
   browser's clock and zone never decide which day it is, so the page and the API can't disagree
   near midnight or when the browser is somewhere else. The conversation itself is read from
   `GET /api/turns?today=true`. */

import { useCallback, useEffect, useRef, useState } from "react";

import { api, type Schema } from "@/lib/api/client";
import type { CardRef } from "@/lib/api/conversation";
import type { Me, SearchSummary } from "@/lib/api/endpoints";
import { unwrap } from "@/lib/api/http";
import { browserZone } from "@/lib/rules";

type TodayState = Schema<"Today">;
type TodayMode = "prompt" | "thread";

function getToday(): Promise<TodayState> {
    return unwrap(api.GET("/api/today"));
}

type TodayLoad =
    | { status: "loading" }
    | { status: "failed"; error: unknown }
    | { status: "ready"; today: TodayState };

/** `GET /api/today`, read on mount and again whenever `reload` is called. A quiet reload (after
    something arrived) keeps what's shown while it reads, and keeps it if the read fails. */
export function useToday(): {
    state: TodayLoad;
    reload: (opts?: { quiet?: boolean }) => Promise<void>;
} {
    const [state, setState] = useState<TodayLoad>({ status: "loading" });
    const latest = useRef(0);
    const live = useRef(true);

    const reload = useCallback(async ({ quiet = false }: { quiet?: boolean } = {}) => {
        const call = ++latest.current;
        if (!quiet) setState({ status: "loading" });
        try {
            const today = await getToday();
            if (live.current && call === latest.current) setState({ status: "ready", today });
        } catch (error) {
            if (!live.current || call !== latest.current) return;
            setState((current) =>
                quiet && current.status === "ready" ? current : { status: "failed", error },
            );
        }
    }, []);

    useEffect(() => {
        live.current = true;
        reload().catch(() => undefined);
        return () => {
            live.current = false;
        };
    }, [reload]);

    return { state, reload };
}

/** The conversation once the recruiter has written there today (the API's `started`, or a
    message sent from this page), or while a message is on its way. */
export function todayMode(started: boolean, sending = false): TodayMode {
    return started || sending ? "thread" : "prompt";
}

/** The recruiter's needs card (`needs:user:<id>`). */
export function needsCardFor(userId: string): CardRef {
    return { type: "needs", ref: `user:${userId}` };
}

/** The recruiter's stats card across every search (`stats:user:<id>`). */
export function statsCardFor(userId: string): CardRef {
    return { type: "stats", ref: `user:${userId}` };
}

/** The cards under the summary on the prompt: the summary's own, with the needs card first, and
    the recruiter's needs card when the summary has none (or there's no summary yet). */
export function promptCards(
    summary: { cards: readonly CardRef[] } | null,
    userId: string,
): CardRef[] {
    const own = summary?.cards ?? [];
    const needs = own.find((c) => c.type === "needs") ?? needsCardFor(userId);
    return [needs, ...own.filter((c) => c !== needs && c.type !== "needs")];
}

/** "7:00 AM" for "07:00", the time on the recruiter's own clock. */
export function clockLabel(hhmm: string): string | null {
    const [h, m] = hhmm.split(":").map(Number);
    if (h === undefined || m === undefined || Number.isNaN(h) || Number.isNaN(m)) return null;
    return new Date(2026, 0, 1, h, m).toLocaleTimeString("en-US", {
        hour: "numeric",
        minute: "2-digit",
    });
}

/** "Toronto" for "America/Toronto". */
export function zoneCity(tz: string): string {
    return (tz.split("/").pop() ?? tz).replace(/_/g, " ");
}

/** The line shown when there's no summary yet today. The time is `brief_at` on the recruiter's
    clock, and whether it has passed comes from the API's `brief_due_at`. When the browser is in
    another zone, the line names the recruiter's. It points at what's waiting only when something
    is. */
export function noSummaryLine(
    today: Pick<TodayState, "brief_at" | "brief_due_at" | "tz" | "needs_total">,
    now: Date,
    zone: string | null = browserZone(),
): string {
    const due = new Date(today.brief_due_at);
    const time = clockLabel(today.brief_at);
    const waiting = today.needs_total > 0;
    if (time && !Number.isNaN(due.getTime()) && now < due) {
        const where = zone && zone !== today.tz ? ` ${zoneCity(today.tz)} time` : "";
        const arrives = `Your summary of the day arrives at ${time}${where}.`;
        return waiting ? `${arrives} Until then, here's what's waiting.` : arrives;
    }
    return waiting
        ? "There's no summary yet today. Here's what's waiting."
        : "There's no summary yet today.";
}

/** "Saturday, November 28" for the API's `date` ("2026-11-28"), the recruiter's day. */
export function dayLine(isoDate: string): string | null {
    const [y, m, d] = isoDate.split("-").map(Number);
    if (!y || !m || !d) return null;
    return new Date(y, m - 1, d).toLocaleDateString("en-US", {
        weekday: "long",
        month: "long",
        day: "numeric",
    });
}

/** "Daily at 7:00 AM", for the top bar's link to the summary's time. */
export function dailyLabel(briefAt: string): string {
    const time = clockLabel(briefAt);
    return time ? `Daily at ${time}` : "Daily summary";
}

export interface SetupStep {
    key: "gmail" | "address" | "search";
    title: string;
    detail: string;
    done: boolean;
    /** Where the step is done. */
    to: string;
}

/** The first-run checklist on Today: what Parley needs before it can send, and a first search.
    Null once every step is done, so the checklist goes away. A draft's plan is where its search
    starts, so an unstarted draft links there. */
export function setupSteps(
    me: Pick<Me, "connections" | "rules">,
    searches: readonly Pick<SearchSummary, "id" | "status">[],
): SetupStep[] | null {
    const draft = searches.find((s) => s.status === "draft");
    const steps: SetupStep[] = [
        {
            key: "gmail",
            title: "Connect Gmail",
            detail: "Parley sends from your Gmail, so nothing goes out until it's connected.",
            done: me.connections.some((c) => c.provider === "gmail" && c.status === "ok"),
            to: "/settings#email",
        },
        {
            key: "address",
            title: "Add a postal address",
            detail: "Every email's footer includes one, as commercial email in Canada and the US must.",
            done: me.rules.footer.address.trim() !== "",
            to: "/settings#email-footer",
        },
        {
            key: "search",
            title: "Start a search",
            detail: draft
                ? "Your plan is drafted. Press Start on it when it's ready."
                : "Paste a job description and Parley drafts a plan for you to check.",
            done: searches.some((s) => s.status !== "draft"),
            to: draft ? `/searches/${encodeURIComponent(draft.id)}` : "/new",
        },
    ];
    return steps.every((s) => s.done) ? null : steps;
}
