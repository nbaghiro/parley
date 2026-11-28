/* Reading card data that arrives loosely typed (plan 5): the notice and file cards, and where an
   unknown card links to. */

export type NoticeLevel = "info" | "warning" | "error";
export type NoticeFix = { verb: string; label: string };
export type NoticeData = { level: NoticeLevel; title: string; text: string; fix: NoticeFix | null; resolved: boolean };

const FIX_LABELS: Record<string, string> = {
  reconnect_gmail: "Reconnect Gmail",
  retry: "Try again",
  resume: "Resume",
  raise_limit: "Raise the limit",
  dismiss: "Dismiss",
};

/** "reconnect_gmail" as a button label when the API doesn't send one. */
export function fixLabel(verb: string): string {
  const known = FIX_LABELS[verb];
  if (known) return known;
  const words = verb.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "Fix";
}

function obj(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

export function toNoticeData(data: unknown): NoticeData {
  const d = obj(data);
  const rawLevel = str(d.level);
  const level: NoticeLevel = rawLevel === "error" || rawLevel === "bad" ? "error" : rawLevel === "info" ? "info" : "warning";
  let fix: NoticeFix | null = null;
  if (typeof d.fix === "string" && d.fix) fix = { verb: d.fix, label: fixLabel(d.fix) };
  else if (d.fix && typeof d.fix === "object") {
    const f = obj(d.fix);
    const verb = str(f.verb) || str(f.action);
    if (verb) fix = { verb, label: str(f.label) || fixLabel(verb) };
  }
  return {
    level,
    title: str(d.title),
    text: str(d.text) || str(d.message),
    fix,
    resolved: d.resolved === true || typeof d.resolved_at === "string",
  };
}

export type FileData = {
  key: string;
  name: string;
  pages: number | null;
  /** The first lines, shown until the file is opened. */
  preview: string;
  /** The whole extracted text, which only the `open` action returns; null until then. */
  text: string | null;
};

export function toFileData(data: unknown, ref: string): FileData {
  const d = obj(data);
  const lines = Array.isArray(d.lines) ? d.lines.filter((l): l is string => typeof l === "string").join("\n") : "";
  const text = typeof d.text === "string" ? d.text : null;
  return {
    key: str(d.file_key) || ref.slice(ref.indexOf(":") + 1),
    name: str(d.name) || "Attached file",
    pages: typeof d.pages === "number" ? d.pages : null,
    preview: lines || text || "",
    text,
  };
}

/** "2 pages" beside a file's name; nothing for a text file. */
export function pagesLabel(pages: number | null): string {
  if (pages === null || pages <= 0) return "";
  return `${pages} page${pages === 1 ? "" : "s"}`;
}

/** Where an unknown card's link goes: the search it belongs to, when the ref names one. */
export function unknownCardHref(ref: string): string | null {
  const [kind, id] = ref.split(":");
  if (kind === "search" && id) return `/searches/${encodeURIComponent(id)}`;
  return null;
}
