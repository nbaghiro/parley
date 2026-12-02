/* Today (plan sections 1 and 13, M6): the page opens on the centered prompt with the morning
   summary and what needs the recruiter, and turns into the Today conversation once they send
   something.

   What the page opens on comes from `GET /api/today`, which works out the day, the morning
   summary and whether the recruiter has written in the Today conversation today in the
   recruiter's own time zone (`rules.quiet_hours.tz`), the same way the brief job does. The
   browser's clock and zone never decide which day it is, so the page and the API can't disagree
   near midnight or when the browser is somewhere else. The conversation itself is read from
   `GET /api/messages?today=1`. */

import { useCallback, useEffect, useRef, useState } from "react";

import { api, type Schema } from "@/lib/api/client";
import type { CardRef } from "@/lib/api/conversation";
import { unwrap } from "@/lib/api/http";

export type TodayState = Schema<"Today">;
export type TodaySummary = Schema<"TodaySummary">;
export type TodayMode = "prompt" | "thread";

export function getToday(): Promise<TodayState> {
  return unwrap(api.GET("/api/today"));
}

export type TodayLoad =
  | { status: "loading" }
  | { status: "failed"; error: unknown }
  | { status: "ready"; today: TodayState };

/** `GET /api/today`, read on mount and again whenever `reload` is called. A quiet reload (after
    something arrived) keeps what's shown while it reads, and keeps it if the read fails. */
export function useToday(): { state: TodayLoad; reload: (opts?: { quiet?: boolean }) => Promise<void> } {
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
      setState((current) => (quiet && current.status === "ready" ? current : { status: "failed", error }));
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
export function promptCards(summary: { cards: readonly CardRef[] } | null, userId: string): CardRef[] {
  const own = summary?.cards ?? [];
  const needs = own.find((c) => c.type === "needs") ?? needsCardFor(userId);
  return [needs, ...own.filter((c) => c !== needs && c.type !== "needs")];
}

/** "7:00 AM" for "07:00", the time on the recruiter's own clock. */
export function clockLabel(hhmm: string): string | null {
  const [h, m] = hhmm.split(":").map(Number);
  if (h === undefined || m === undefined || Number.isNaN(h) || Number.isNaN(m)) return null;
  return new Date(2026, 0, 1, h, m).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
}

/** "Toronto" for "America/Toronto". */
export function zoneCity(tz: string): string {
  return (tz.split("/").pop() ?? tz).replace(/_/g, " ");
}

/** The browser's own time zone, or null when it can't be read. */
export function browserZone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone ?? null;
  } catch {
    return null;
  }
}

/** The line shown when there's no summary yet today. The time is `brief_at` on the recruiter's
    clock, and whether it has passed comes from the API's `brief_due_at`. When the browser is in
    another zone, the line names the recruiter's. */
export function noSummaryLine(
  today: Pick<TodayState, "brief_at" | "brief_due_at" | "tz">,
  now: Date,
  zone: string | null = browserZone(),
): string {
  const due = new Date(today.brief_due_at);
  const time = clockLabel(today.brief_at);
  if (time && !Number.isNaN(due.getTime()) && now < due) {
    const where = zone && zone !== today.tz ? ` ${zoneCity(today.tz)} time` : "";
    return `Your summary of the day arrives at ${time}${where}. Until then, here's what's waiting.`;
  }
  return "There's no summary yet today. Here's what's waiting.";
}

/** "Saturday, November 28" for the API's `date` ("2026-11-28"), the recruiter's day. */
export function dayLine(isoDate: string): string | null {
  const [y, m, d] = isoDate.split("-").map(Number);
  if (!y || !m || !d) return null;
  return new Date(y, m - 1, d).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
}

/** "Daily at 7:00 AM", for the top bar's link to the summary's time. */
export function dailyLabel(briefAt: string): string {
  const time = clockLabel(briefAt);
  return time ? `Daily at ${time}` : "Daily summary";
}
