import { afterEach, describe, expect, it } from "vitest";

import { ApiError, setFetcher, setTokenSource } from "@/lib/api/http";
import { must } from "@/test/helpers";

import { SseParser, streamMessage, toStreamEvent, type StreamEvent } from "./stream";

let restore: (() => void)[] = [];
afterEach(() => {
    restore.forEach((r) => {
        r();
    });
    restore = [];
});

describe("SseParser", () => {
    it("returns complete events and keeps a block split across chunks", () => {
        const parser = new SseParser();
        expect(parser.feed('event: text\ndata: {"delta":"I read')).toEqual([]);
        expect(parser.feed(' it"}\n\nevent: done\ndata: {"id":"m1"}\n\n')).toEqual([
            { event: "text", data: '{"delta":"I read it"}' },
            { event: "done", data: '{"id":"m1"}' },
        ]);
    });

    it("handles CRLF, comments, multi-line data and a missing final blank line", () => {
        const parser = new SseParser();
        expect(
            parser.feed(": keep-alive\r\n\r\nevent: status\r\ndata: one\r\ndata: two\r\n\r\n"),
        ).toEqual([{ event: "status", data: "one\ntwo" }]);
        expect(parser.feed("event: done\ndata: {}")).toEqual([]);
        expect(parser.flush()).toEqual([{ event: "done", data: "{}" }]);
        expect(parser.flush()).toEqual([]);
    });

    it("defaults the event name to message and skips blocks without data", () => {
        const parser = new SseParser();
        expect(parser.feed("event: text\n\ndata: x\n\n")).toEqual([
            { event: "message", data: "x" },
        ]);
    });
});

describe("toStreamEvent", () => {
    it("reads each of Parley's events", () => {
        expect(toStreamEvent({ event: "message", data: '{"id":"m2","speaker":"parley"}' })).toEqual(
            { event: "message", id: "m2", speaker: "parley" },
        );
        expect(toStreamEvent({ event: "message", data: '{"id":"m3"}' })).toEqual({
            event: "message",
            id: "m3",
            speaker: "parley",
        });
        expect(toStreamEvent({ event: "text", data: '{"delta":"Hi"}' })).toEqual({
            event: "text",
            delta: "Hi",
        });
        expect(
            toStreamEvent({
                event: "card",
                data: '{"type":"plan","ref":"search:s1","key":"plan:search:s1"}',
            }),
        ).toEqual({
            event: "card",
            type: "plan",
            ref: "search:s1",
        });
        expect(
            toStreamEvent({ event: "status", data: '{"text":"Reading the description"}' }),
        ).toEqual({ event: "status", text: "Reading the description" });
        expect(toStreamEvent({ event: "done", data: '{"id":null}' })).toEqual({
            event: "done",
            id: "",
        });
        expect(toStreamEvent({ event: "error", data: '{"text":"Failed"}' })).toEqual({
            event: "error",
            text: "Failed",
        });
    });

    it("ignores unknown events and cards without a ref, and reads plain-text payloads", () => {
        expect(toStreamEvent({ event: "ping", data: "{}" })).toBeNull();
        expect(toStreamEvent({ event: "card", data: '{"type":"plan"}' })).toBeNull();
        expect(
            toStreamEvent({ event: "card", data: '{"type":"shortlist","ref":"search:s1"}' }),
        ).toBeNull();
        expect(toStreamEvent({ event: "card", data: '{"ref":"stats:search:s1"}' })).toEqual({
            event: "card",
            type: "stats",
            ref: "stats:search:s1",
        });
        expect(toStreamEvent({ event: "text", data: "plain words" })).toEqual({
            event: "text",
            delta: "plain words",
        });
        expect(toStreamEvent({ event: "error", data: "Server fell over" })).toEqual({
            event: "error",
            text: "Server fell over",
        });
    });
});

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
    const encoder = new TextEncoder();
    return new ReadableStream({
        start(controller) {
            chunks.forEach((c) => {
                controller.enqueue(encoder.encode(c));
            });
            controller.close();
        },
    });
}

describe("streamMessage", () => {
    it("posts the message with the bearer token and emits events as they arrive", async () => {
        let seen: Request | undefined;
        let sentBody = "";
        restore.push(setTokenSource(() => Promise.resolve("tok")));
        restore.push(
            setFetcher(async (request) => {
                seen = request;
                sentBody = await request.text();
                return new Response(
                    streamOf([
                        'event: message\ndata: {"id":"m2","speaker":"parley"}\n\nevent: text\ndata: {"delta":"Here"}\n\n',
                        'event: text\ndata: {"delta":"\'s the plan."}\n\nevent: card\ndata: {"type":"plan","ref":"search:s1"}\n\n',
                        'event: done\ndata: {"id":"m2"}\n\n',
                    ]),
                    { status: 200, headers: { "Content-Type": "text/event-stream" } },
                );
            }),
        );
        const events: StreamEvent[] = [];
        await streamMessage({ search_id: "s1", body: "Hello", files: ["k1"] }, (e) =>
            events.push(e),
        );
        expect(seen?.method).toBe("POST");
        expect(new URL(must(seen).url).pathname).toBe("/api/chat");
        expect(seen?.headers.get("Authorization")).toBe("Bearer tok");
        expect(JSON.parse(sentBody)).toEqual({ search_id: "s1", body: "Hello", files: ["k1"] });
        expect(events.map((e) => e.event)).toEqual(["message", "text", "text", "card", "done"]);
    });

    it("rejects with the API's error when the message is refused", async () => {
        restore.push(
            setFetcher(() =>
                Promise.resolve(
                    new Response(
                        JSON.stringify({
                            detail: {
                                code: "empty_message",
                                message: "Write a message or attach a file.",
                            },
                        }),
                        { status: 422 },
                    ),
                ),
            ),
        );
        const error = await streamMessage({ body: "" }, () => undefined).catch((e: unknown) => e);
        expect(error).toBeInstanceOf(ApiError);
        expect(error).toMatchObject({ status: 422 });
    });

    it("turns a network failure into status 0", async () => {
        restore.push(setFetcher(() => Promise.reject(new TypeError("Failed to fetch"))));
        const error = await streamMessage({ body: "x" }, () => undefined).catch((e: unknown) => e);
        expect(error).toBeInstanceOf(ApiError);
        expect(error).toMatchObject({ status: 0 });
    });

    it("ends with an error, not a refusal, when the connection breaks after the API accepted the message", async () => {
        restore.push(
            setFetcher(() =>
                Promise.resolve(
                    new Response(
                        new ReadableStream({
                            start(controller) {
                                controller.error(new TypeError("network error"));
                            },
                        }),
                        { status: 200 },
                    ),
                ),
            ),
        );
        const events: StreamEvent[] = [];
        await streamMessage({ body: "x" }, (e) => events.push(e));
        expect(events).toEqual([{ event: "error", text: "" }]);
    });

    it("adds an error when the stream closes without done", async () => {
        restore.push(
            setFetcher(() =>
                Promise.resolve(
                    new Response(streamOf(['event: text\ndata: {"delta":"Half"}\n\n']), {
                        status: 200,
                    }),
                ),
            ),
        );
        const events: StreamEvent[] = [];
        await streamMessage({ body: "x" }, (e) => events.push(e));
        expect(events.at(-1)).toEqual({ event: "error", text: "" });
    });
});
