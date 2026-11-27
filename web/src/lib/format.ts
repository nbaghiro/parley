/** "Friday, November 27", the date line above the Today question. */
export function formatDayLine(date: Date, locale = "en-US"): string {
  return date.toLocaleDateString(locale, { weekday: "long", month: "long", day: "numeric" });
}
