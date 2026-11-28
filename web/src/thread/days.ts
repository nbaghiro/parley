/* Labels in the thread: day dividers and times (d2: "Today", "Wednesday, November 12"), and the
   role shown in small type beside "Parley". */

const ROLES: Record<string, string> = { planner: "Planner", sourcer: "Sourcer", writer: "Writer" };

export function roleLabel(speaker: string): string {
  return ROLES[speaker] ?? "";
}

function sameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
}

/** "Today", "Yesterday", "Wednesday, November 12", or with the year when it isn't this year. */
export function dayLabel(date: Date, now: Date = new Date(), locale = "en-US"): string {
  if (sameDay(date, now)) return "Today";
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (sameDay(date, yesterday)) return "Yesterday";
  const opts: Intl.DateTimeFormatOptions = { weekday: "long", month: "long", day: "numeric" };
  if (date.getFullYear() !== now.getFullYear()) opts.year = "numeric";
  return date.toLocaleDateString(locale, opts);
}

/** "9:42 AM", the time beside a message. */
export function timeLabel(date: Date, locale = "en-US"): string {
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString(locale, { hour: "numeric", minute: "2-digit" });
}

/** Items grouped under the day they were written, oldest first, as the thread shows them. */
export function groupByDay<T extends { created_at: string }>(items: readonly T[], now: Date = new Date()): { label: string; key: string; items: T[] }[] {
  const groups: { label: string; key: string; items: T[] }[] = [];
  for (const item of items) {
    const date = new Date(item.created_at);
    const key = Number.isNaN(date.getTime()) ? "unknown" : `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;
    const last = groups[groups.length - 1];
    if (last && last.key === key) last.items.push(item);
    else groups.push({ key, label: key === "unknown" ? "Earlier" : dayLabel(date, now), items: [item] });
  }
  return groups;
}
