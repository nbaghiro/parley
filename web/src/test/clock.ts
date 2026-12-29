import { vi } from "vitest";

/** A fixed afternoon, local time, so fixtures placed "today" can't cross midnight mid-run. */
const NOW = new Date(2026, 11, 2, 15, 0);

/** `h:m` local time on NOW's day, or `daysAgo` days before it, as an ISO string. */
export function todayAt(h: number, m = 0, daysAgo = 0): string {
    const d = new Date(NOW);
    d.setDate(d.getDate() - daysAgo);
    d.setHours(h, m, 0, 0);
    return d.toISOString();
}

/** Fakes Date alone (timers stay real) at NOW, moving on with real time. Undone by vi.useRealTimers. */
export function freezeClock(): void {
    vi.useFakeTimers({ toFake: ["Date"], shouldAdvanceTime: true });
    vi.setSystemTime(NOW);
}
