/* Labels for when things happen: the thread's day dividers and times (d2: "Today", "Wednesday,
   November 12"), and the one "when" the cards, the person's timeline and Ground rules share. */

function daysFrom(now: Date, date: Date): number {
    const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
    return Math.round((start(date) - start(now)) / 86_400_000);
}

/** "Today", "Yesterday", "Wednesday, November 12", or with the year when it isn't this year. */
export function dayLabel(date: Date, now: Date = new Date(), locale = "en-US"): string {
    const days = daysFrom(now, date);
    if (days === 0) return "Today";
    if (days === -1) return "Yesterday";
    const opts: Intl.DateTimeFormatOptions = { weekday: "long", month: "long", day: "numeric" };
    if (date.getFullYear() !== now.getFullYear()) opts.year = "numeric";
    return date.toLocaleDateString(locale, opts);
}

/** "today 9:00 AM", "tomorrow 9:00 AM", "yesterday 9:00 AM", "Thu 9:00 AM" later this week,
    otherwise "Dec 14 9:00 AM" (with the year for a past one in another year), in the browser's
    time zone. Worded as the API's `status.when` words its next-step lines. */
export function whenLabel(iso: string | null | undefined, now: Date = new Date()): string {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    const time = timeLabel(date);
    const days = daysFrom(now, date);
    if (days === 0) return `today ${time}`;
    if (days === 1) return `tomorrow ${time}`;
    if (days === -1) return `yesterday ${time}`;
    if (days > 1 && days < 7)
        return `${date.toLocaleDateString("en-US", { weekday: "short" })} ${time}`;
    const opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" };
    if (days < 0 && date.getFullYear() !== now.getFullYear()) opts.year = "numeric";
    return `${date.toLocaleDateString("en-US", opts)} ${time}`;
}

/** "9:42 AM", the time beside a message. */
export function timeLabel(date: Date, locale = "en-US"): string {
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleTimeString(locale, { hour: "numeric", minute: "2-digit" });
}

/** Items grouped under the day they were written, oldest first, as the thread shows them. */
export function groupByDay<T extends { created_at: string }>(
    items: readonly T[],
    now: Date = new Date(),
): { label: string; key: string; items: T[] }[] {
    const groups: { label: string; key: string; items: T[] }[] = [];
    for (const item of items) {
        const date = new Date(item.created_at);
        const key = Number.isNaN(date.getTime()) ? "unknown" : date.toDateString();
        const last = groups[groups.length - 1];
        if (last?.key === key) last.items.push(item);
        else
            groups.push({
                key,
                label: key === "unknown" ? "Earlier" : dayLabel(date, now),
                items: [item],
            });
    }
    return groups;
}
