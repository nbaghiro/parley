/* The chat stream (plan section 6): POST /api/messages answers with text/event-stream, and this
   turns the bytes into the six events Parley sends. EventSource can't POST or carry a bearer
   header, so the body is read with fetch and parsed here. */

import { ApiError, authorizedSend } from "@/lib/api/http";

export type StreamEvent =
  | { event: "message"; id: string; speaker: string }
  | { event: "text"; delta: string }
  | { event: "card"; type: string; ref: string }
  | { event: "status"; text: string }
  | { event: "done"; id: string }
  /** `notice` is the notice card's key when the API recorded the failure as one. */
  | { event: "error"; text: string; notice?: string | null };

const KNOWN = new Set(["message", "text", "card", "status", "done", "error"]);

/** One server-sent event block as written on the wire. */
type RawEvent = { event: string; data: string };

/** An incremental parser: feed it chunks as they arrive, get back the complete events. Handles
    blocks split across chunks, CRLF line endings, comments and multi-line data. */
export class SseParser {
  private buffer = "";

  feed(chunk: string): RawEvent[] {
    this.buffer += chunk.replace(/\r\n?/g, "\n");
    const out: RawEvent[] = [];
    let cut = this.buffer.indexOf("\n\n");
    while (cut !== -1) {
      const block = this.buffer.slice(0, cut);
      this.buffer = this.buffer.slice(cut + 2);
      const parsed = parseBlock(block);
      if (parsed) out.push(parsed);
      cut = this.buffer.indexOf("\n\n");
    }
    return out;
  }

  /** Whatever is left when the stream ends without a closing blank line. */
  flush(): RawEvent[] {
    const rest = this.buffer;
    this.buffer = "";
    const parsed = rest.trim() ? parseBlock(rest) : null;
    return parsed ? [parsed] : [];
  }
}

function parseBlock(block: string): RawEvent | null {
  let event = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
  }
  if (data.length === 0) return null;
  return { event, data: data.join("\n") };
}

/** A raw event as one of Parley's, or null for anything it doesn't send (ignored, not fatal). */
export function toStreamEvent(raw: RawEvent): StreamEvent | null {
  if (!KNOWN.has(raw.event)) return null;
  let data: Record<string, unknown>;
  try {
    const parsed = JSON.parse(raw.data) as unknown;
    data = parsed && typeof parsed === "object" ? (parsed as Record<string, unknown>) : {};
  } catch {
    // A plain-text payload still says something useful for text and errors.
    data = raw.event === "text" ? { delta: raw.data } : { text: raw.data };
  }
  const str = (key: string) => (typeof data[key] === "string" ? (data[key] as string) : "");
  switch (raw.event) {
    case "message":
      return { event: "message", id: str("id"), speaker: str("speaker") || "planner" };
    case "text":
      return { event: "text", delta: str("delta") };
    case "card":
      return str("ref") ? { event: "card", type: str("type") || str("ref").split(":")[0]!, ref: str("ref") } : null;
    case "status":
      return { event: "status", text: str("text") };
    case "done":
      return { event: "done", id: str("id") };
    default:
      return { event: "error", text: str("text") || str("message"), notice: str("notice") || null };
  }
}

export type SendBody = { search_id?: string | null; body: string; files?: string[] };

/** POST /api/messages and call `onEvent` for each event until the stream ends. Resolves when it
    has; rejects with an ApiError when the API refuses the message before streaming. A stream
    that closes without `done` or `error` gets a synthetic error, so the page never waits on a
    reply that isn't coming. */
export async function streamMessage(body: SendBody, onEvent: (event: StreamEvent) => void, signal?: AbortSignal): Promise<void> {
  const request = new Request(new URL("/api/messages", window.location.origin), {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify(body),
    signal,
  });
  let response: Response;
  try {
    response = await authorizedSend(request);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "network");
  }
  if (!response.ok) {
    const text = await response.text().catch(() => "");
    let detail: unknown = text;
    try {
      const parsed = JSON.parse(text) as { detail?: unknown };
      detail = parsed && typeof parsed === "object" && "detail" in parsed ? parsed.detail : parsed;
    } catch {
      // keep the text
    }
    throw new ApiError(response.status, detail);
  }

  let finished = false;
  const emit = (raw: RawEvent) => {
    const event = toStreamEvent(raw);
    if (!event) return;
    if (event.event === "done" || event.event === "error") finished = true;
    onEvent(event);
  };

  const parser = new SseParser();
  if (response.body) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      parser.feed(decoder.decode(value, { stream: true })).forEach(emit);
    }
    parser.feed(decoder.decode()).forEach(emit);
  } else {
    parser.feed(await response.text()).forEach(emit);
  }
  parser.flush().forEach(emit);
  if (!finished) onEvent({ event: "error", text: "" });
}
