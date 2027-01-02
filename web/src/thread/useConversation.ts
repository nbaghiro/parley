/* A search's conversation, or the Today conversation when the id is null: the thread from
   GET /api/turns, older pages on request, and Parley's reply streaming in after the recruiter
   sends (POST /api/chat). Once the stream is done the latest page is read again, so what's on
   screen is what the API stored. Parley also posts on its own (a sourcing round, a hand-off, a
   proposal), so the latest page is read every `pollMs` while the tab is visible and nothing is
   being sent. When the read after a reply fails, the next poll stands in for it. */

import { useCallback, useEffect, useRef, useState } from "react";

import { cardKey, listTurns, type CardRef, type Turn, type Upload } from "@/lib/api/conversation";
import { cardStore } from "@/lib/cards";
import { describeError } from "@/lib/api/http";
import { prefersReducedMotion } from "@/ui/theme";

import { pacer } from "./reveal";
import { streamMessage, type StreamEvent } from "./stream";

export interface StreamingReply {
    /** Parley's turn id once the API has stored it. */
    id: string | null;
    speaker: string;
    text: string;
    cards: CardRef[];
    /** "Scoring 38 people" while Parley works; null when it's writing or done. */
    status: string | null;
    error: string | null;
}

export interface Outgoing {
    body: string;
    files: Upload[];
    at: string;
}

interface ConversationState {
    status: "loading" | "ready" | "failed";
    error: unknown;
    turns: Turn[];
    hasEarlier: boolean;
    loadingEarlier: boolean;
    earlierError: string | null;
    /** The recruiter's message on its way, shown until the thread is read again. */
    outgoing: Outgoing | null;
    reply: StreamingReply | null;
    sending: boolean;
}

const EMPTY_REPLY: StreamingReply = {
    id: null,
    speaker: "parley",
    text: "",
    cards: [],
    status: null,
    error: null,
};

export const STREAM_FAILED =
    "Parley couldn't finish that reply. Your message was saved, so you can ask again.";

/** Fold one stream event into the reply on screen. */
export function applyEvent(reply: StreamingReply, event: StreamEvent): StreamingReply {
    switch (event.event) {
        case "message":
            return { ...reply, id: event.id || reply.id, speaker: event.speaker || reply.speaker };
        case "text":
            return { ...reply, text: reply.text + event.delta, status: null };
        case "card":
            return reply.cards.some((c) => c.ref === event.ref)
                ? reply
                : { ...reply, cards: [...reply.cards, { type: event.type, ref: event.ref }] };
        case "status":
            return { ...reply, status: event.text || null };
        case "done":
            return { ...reply, status: null };
        case "error":
            // The API's text is a whole sentence already; the fallback is for a stream that
            // ended without one.
            return { ...reply, status: null, error: event.text || STREAM_FAILED };
    }
}

/** Merge an older page in front of the turns already shown, without repeats. */
export function prependPage(older: readonly Turn[], current: readonly Turn[]): Turn[] {
    const seen = new Set(current.map((m) => m.id));
    return [...older.filter((m) => !seen.has(m.id)), ...current];
}

/** The stored turns to show while `outgoing` is still on screen. A thread read that started
    before the recruiter sent can come back after the API stored their turn (and maybe part of the
    reply), and showing both would put the message on screen twice. So the last stored turn of
    theirs with the same text, and everything after it, waits for the read after the reply. */
export function withoutOutgoing(turns: Turn[], outgoing: Outgoing | null): Turn[] {
    if (!outgoing) return turns;
    const last = turns.findLastIndex((m) => m.speaker === "you" && m.body === outgoing.body);
    return last === -1 ? turns : turns.slice(0, last);
}

/** Fold a fresh latest page into the turns on screen: older pages already loaded stay in front,
    and anything in the page replaces what was there. */
export function mergeLatest(current: readonly Turn[], page: readonly Turn[]): Turn[] {
    const first = page[0];
    if (!first) return [...current];
    const inPage = new Set(page.map((m) => m.id));
    return [
        ...current.filter((m) => !inPage.has(m.id) && m.created_at < first.created_at),
        ...page,
    ];
}

/** The turns in `next` that `current` doesn't have, or has with other words or cards: Parley's
    turn is stored empty while it's written (in another tab, or before a reload), and fills in
    later. */
export function changes(current: readonly Turn[], next: readonly Turn[]): Turn[] {
    const shown = new Map(current.map((m) => [m.id, m]));
    return next.filter((m) => {
        const before = shown.get(m.id);
        return before?.body !== m.body || JSON.stringify(before.cards) !== JSON.stringify(m.cards);
    });
}

/** What's left of the streamed reply once the stored turns are read: the API writes a failure
    into Parley's stored turn, but one that never reached it (the connection dropped first) stays
    on screen with its error until the next send. */
function settledReply(
    reply: StreamingReply | null,
    stored: readonly Turn[],
): StreamingReply | null {
    if (!reply?.error || stored.some((t) => t.id === reply.id)) return null;
    return { ...reply, text: "", cards: [] };
}

type SendResult = { ok: true } | { ok: false; error: string };

interface ConversationOptions {
    onReplyDone?: (cards: CardRef[]) => void;
    /** Turns that arrived or changed on a poll, not from the recruiter's own send. */
    onArrived?: (turns: Turn[]) => void;
    /** Read the latest page this often (ms) while the tab is visible; 0 or unset to not poll. */
    pollMs?: number;
}

export function useConversation(searchId: string | null, options: ConversationOptions = {}) {
    const [state, setState] = useState<ConversationState>({
        status: "loading",
        error: null,
        turns: [],
        hasEarlier: false,
        loadingEarlier: false,
        earlierError: null,
        outgoing: null,
        reply: null,
        sending: false,
    });
    const before = useRef<string | null>(null);
    /** Whether older pages than the latest are on screen, so a fresh latest page mustn't reset `before`. */
    const loadedEarlier = useRef(false);
    const abort = useRef<AbortController | null>(null);
    const onReplyDone = useRef(options.onReplyDone);
    const onArrived = useRef(options.onArrived);
    const current = useRef(state);
    useEffect(() => {
        onReplyDone.current = options.onReplyDone;
        onArrived.current = options.onArrived;
        current.current = state;
    });

    const reload = useCallback(() => {
        setState((s) => ({ ...s, status: "loading", error: null }));
        const controller = new AbortController();
        listTurns(searchId, null, controller.signal)
            .then((page) => {
                before.current = page.before;
                loadedEarlier.current = false;
                setState((s) => ({
                    ...s,
                    status: "ready",
                    turns: withoutOutgoing(page.turns, s.outgoing),
                    hasEarlier: page.before !== null,
                    error: null,
                }));
            })
            .catch((error: unknown) => {
                if (controller.signal.aborted) return;
                setState((s) => ({ ...s, status: "failed", error }));
            });
        return controller;
    }, [searchId]);

    useEffect(() => {
        const controller = reload();
        return () => {
            controller.abort();
            abort.current?.abort();
        };
    }, [reload]);

    const pollMs = options.pollMs ?? 0;
    useEffect(() => {
        if (!pollMs) return;
        let inFlight: AbortController | null = null;
        const timer = setInterval(() => {
            const s = current.current;
            if (inFlight || s.status !== "ready" || s.sending) return;
            if (document.visibilityState === "hidden") return;
            const controller = new AbortController();
            inFlight = controller;
            listTurns(searchId, null, controller.signal)
                .then((page) => {
                    if (controller.signal.aborted) return;
                    const now = current.current;
                    // A send that started meanwhile reads the thread itself when it's done.
                    if (now.sending) return;
                    // The next tick can land before React renders this one, so what's shown is
                    // recorded now and the same turns aren't reported twice.
                    const shown = (next: Partial<ConversationState>) => {
                        current.current = { ...now, ...next };
                    };
                    if (now.outgoing) {
                        if (withoutOutgoing(page.turns, now.outgoing).length === page.turns.length)
                            return;
                        shown({ turns: mergeLatest(now.turns, page.turns), outgoing: null });
                        setState((st) => ({
                            ...st,
                            turns: mergeLatest(st.turns, page.turns),
                            outgoing: null,
                            reply: settledReply(st.reply, page.turns),
                        }));
                        return;
                    }
                    const fresh = changes(now.turns, page.turns);
                    if (fresh.length === 0) return;
                    shown({ turns: mergeLatest(now.turns, page.turns) });
                    setState((st) => ({
                        ...st,
                        turns: mergeLatest(st.turns, page.turns),
                        // A reply whose stream broke stays on screen until Parley's turn shows up.
                        reply: fresh.some((t) => t.speaker === "parley") ? null : st.reply,
                    }));
                    onArrived.current?.(fresh);
                })
                .catch(() => {
                    // A missed poll is retried on the next tick; the thread on screen stays as it is.
                })
                .finally(() => {
                    if (inFlight === controller) inFlight = null;
                });
        }, pollMs);
        return () => {
            clearInterval(timer);
            inFlight?.abort();
        };
    }, [searchId, pollMs]);

    const loadEarlier = useCallback(async () => {
        if (!before.current) return;
        setState((s) => ({ ...s, loadingEarlier: true, earlierError: null }));
        try {
            const page = await listTurns(searchId, before.current);
            before.current = page.before;
            loadedEarlier.current = true;
            setState((s) => ({
                ...s,
                loadingEarlier: false,
                turns: prependPage(page.turns, s.turns),
                hasEarlier: page.before !== null,
            }));
        } catch (error) {
            setState((s) => ({
                ...s,
                loadingEarlier: false,
                earlierError: describeError(error, "Earlier messages couldn't be loaded."),
            }));
        }
    }, [searchId]);

    const send = useCallback(
        async (body: string, files: Upload[] = []): Promise<SendResult> => {
            const controller = new AbortController();
            abort.current?.abort();
            abort.current = controller;
            setState((s) => ({
                ...s,
                outgoing: { body, files, at: new Date().toISOString() },
                reply: { ...EMPTY_REPLY },
                sending: true,
            }));
            let reply: StreamingReply = { ...EMPTY_REPLY };
            const progress = { started: false };
            // A call, not a read: another send or an unmount can abort this one while it awaits.
            const aborted = () => controller.signal.aborted;
            // The reply on screen follows what has arrived at a reading pace (./reveal.ts).
            const instant = prefersReducedMotion();
            const paced = pacer(
                (shown) => {
                    if (!aborted()) setState((s) => ({ ...s, reply: shown }));
                },
                { instant },
            );
            controller.signal.addEventListener("abort", paced.stop);
            try {
                await streamMessage(
                    {
                        search_id: searchId ?? undefined,
                        body,
                        files: files.length ? files.map((f) => f.key) : undefined,
                    },
                    (event) => {
                        progress.started = true;
                        reply = applyEvent(reply, event);
                        // A card waits for the text before it, so its data loads in the meantime.
                        if (event.event === "card" && !instant)
                            cardStore.request(cardKey(event.type, event.ref));
                        paced.update(reply);
                    },
                    controller.signal,
                );
            } catch (error) {
                if (aborted()) return { ok: true };
                if (!progress.started) {
                    // Refused before anything was stored: take the message back so it can be sent again.
                    setState((s) => ({ ...s, outgoing: null, reply: null, sending: false }));
                    return {
                        ok: false,
                        error: describeError(error, "Your message couldn't be sent. Try again."),
                    };
                }
                reply = applyEvent(reply, { event: "error", text: "" });
                paced.update(reply);
            }
            // Let the reveal finish before the stored turn takes the reply's place.
            await paced.drained();
            paced.stop();
            if (aborted()) return { ok: true };
            // The stream is over: read what the API stored.
            try {
                const page = await listTurns(searchId, null, controller.signal);
                if (!loadedEarlier.current) before.current = page.before;
                const hasEarlier = before.current !== null;
                setState((s) => ({
                    ...s,
                    status: "ready",
                    turns: mergeLatest(s.turns, page.turns),
                    hasEarlier,
                    outgoing: null,
                    reply: settledReply(reply, page.turns),
                    sending: false,
                }));
            } catch {
                if (aborted()) return { ok: true };
                setState((s) => ({ ...s, sending: false }));
            }
            onReplyDone.current?.(reply.cards);
            return { ok: true };
        },
        [searchId],
    );

    return { state, send, loadEarlier, reload };
}
