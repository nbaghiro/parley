/* Parley's message text: paragraphs split on blank lines, "- " lists, "## " headings, **bold**
   and *italic*. That's the whole subset the prompts ask for (show cards rather than restate
   them), so a small parser is enough and nothing the model writes is ever rendered as HTML. */

export interface Span {
    text: string;
    bold?: boolean;
    italic?: boolean;
}
type Block =
    { kind: "p"; spans: Span[] } | { kind: "h"; spans: Span[] } | { kind: "ul"; items: Span[][] };

const LIST_ITEM = /^\s*[-*•]\s+/;

export function parseInline(text: string): Span[] {
    const spans: Span[] = [];
    const pattern = /(\*\*([^*]+)\*\*|\*([^*\s][^*]*)\*)/g;
    let last = 0;
    for (const match of text.matchAll(pattern)) {
        const at = match.index;
        if (at > last) spans.push({ text: text.slice(last, at) });
        if (match[2] !== undefined) spans.push({ text: match[2], bold: true });
        else if (match[3] !== undefined) spans.push({ text: match[3], italic: true });
        last = at + match[0].length;
    }
    if (last < text.length) spans.push({ text: text.slice(last) });
    return spans;
}

export function parseProse(text: string): Block[] {
    const blocks: Block[] = [];
    const chunks = text.replace(/\r\n?/g, "\n").split(/\n{2,}/);
    for (const chunk of chunks) {
        const lines = chunk.split("\n").filter((l) => l.trim() !== "");
        if (lines.length === 0) continue;
        const only = lines.length === 1 ? lines[0] : undefined;
        if (only !== undefined && /^#{1,3}\s+/.test(only)) {
            blocks.push({ kind: "h", spans: parseInline(only.replace(/^#{1,3}\s+/, "")) });
            continue;
        }
        if (lines.every((l) => LIST_ITEM.test(l))) {
            blocks.push({
                kind: "ul",
                items: lines.map((l) => parseInline(l.replace(LIST_ITEM, ""))),
            });
            continue;
        }
        // A paragraph keeps its single line breaks as spaces, the way prose reads.
        blocks.push({ kind: "p", spans: parseInline(lines.map((l) => l.trim()).join(" ")) });
    }
    return blocks;
}
