/** "Avery" from "Avery Chen"; falls back to the part of the email before the @. */
export function firstName(name: string, email = ""): string {
    const first = name.trim().split(/\s+/)[0];
    if (first) return first;
    const local = email.split("@")[0] ?? "";
    return local ? local.charAt(0).toUpperCase() + local.slice(1) : "";
}

/** Two letters for an avatar: first and last name, or the first two letters of one word. */
export function initials(name: string, email = ""): string {
    const words = name.trim().split(/\s+/).filter(Boolean);
    const [first, ...rest] = words;
    const last = rest.at(-1);
    if (first && last) return (first.charAt(0) + last.charAt(0)).toUpperCase();
    const single = first ?? email.split("@")[0] ?? "";
    return single.slice(0, 2).toUpperCase() || "?";
}

/** A stable hue (0 to 359) per person, so an avatar keeps its colour everywhere it appears. */
export function avatarHue(seed: string): number {
    let hash = 0;
    for (let i = 0; i < seed.length; i++) hash = (hash * 31 + seed.charCodeAt(i)) >>> 0;
    return hash % 360;
}

/** The Today question. */
export function todayQuestion(name: string, email = ""): string {
    const first = firstName(name, email);
    return first ? `What should we work on, ${first}?` : "What should we work on?";
}

/** "1 needs you", "7 need you". */
export function needLabel(n: number): string {
    return `${String(n)} need${n === 1 ? "s" : ""} you`;
}

/** "2 pages" beside a file's name; nothing for a text file. */
export function pagesLabel(pages: number | null): string {
    if (pages === null || pages <= 0) return "";
    return `${String(pages)} page${pages === 1 ? "" : "s"}`;
}
