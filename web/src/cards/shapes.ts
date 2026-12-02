/* Reading card data that arrives loosely typed: the file card, and where an unknown card links
   to. */

function obj(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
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
