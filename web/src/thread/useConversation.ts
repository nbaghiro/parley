/* A search's conversation, or the Today conversation when the id is null: the thread from GET /api/messages, older pages on request, and the
   reply streaming in after the recruiter sends (POST /api/messages). Once the stream is done the
   latest page is read again, so what's on screen is what the API stored. While a search is live
   the worker posts the Sourcer's messages outside any stream, so the latest page is also read
   every `pollMs` while the tab is visible and nothing is being sent. */

import { useCallback, useEffect, useRef, useState } from "react";

import { listMessages, type CardRef, type Message, type Upload } from "@/lib/api/conversation";
import { describeError } from "@/lib/api/http";

import { streamMessage, type StreamEvent } from "./stream";

export type StreamingReply = {
  speaker: string;
  text: string;
  cards: CardRef[];
  /** "Scoring 38 people" while Parley works; null when it's writing or done. */
  status: string | null;
  error: string | null;
  /** True when the API recorded the failure as a notice card, which the stored thread shows. */
  noticed: boolean;
};

export type Outgoing = { body: string; files: Upload[]; at: string };

export type ConversationState = {
  status: "loading" | "ready" | "failed";
  error: unknown;
  messages: Message[];
  hasEarlier: boolean;
  loadingEarlier: boolean;
  earlierError: string | null;
  /** The recruiter's message on its way, shown until the thread is read again. */
  outgoing: Outgoing | null;
  reply: StreamingReply | null;
  sending: boolean;
};

const EMPTY_REPLY: StreamingReply = { speaker: "planner", text: "", cards: [], status: null, error: null, noticed: false };

export const STREAM_FAILED = "Parley couldn't finish that reply. Your message was saved, so you can ask again.";

/** Fold one stream event into the reply on screen. */
export function applyEvent(reply: StreamingReply, event: StreamEvent): StreamingReply {
  switch (event.event) {
    case "message":
      return { ...reply, speaker: event.speaker || reply.speaker };
    case "text":
      return { ...reply, text: reply.text + event.delta, status: null };
    case "card":
      return reply.cards.some((c) => c.ref === event.ref) ? reply : { ...reply, cards: [...reply.cards, { type: event.type, ref: event.ref }] };
    case "status":
      return { ...reply, status: event.text || null };
    case "done":
      return { ...reply, status: null };
    case "error":
      // With a notice card the card carries the explanation and the fix; otherwise say it here.
      if (event.notice) return { ...reply, status: null, error: event.text || STREAM_FAILED, noticed: true };
      return { ...reply, status: null, error: event.text ? `${STREAM_FAILED} ${event.text}` : STREAM_FAILED };
  }
}

/** Merge an older page in front of the messages already shown, without repeats. */
export function prependPage(older: readonly Message[], current: readonly Message[]): Message[] {
  const seen = new Set(current.map((m) => m.id));
  return [...older.filter((m) => !seen.has(m.id)), ...current];
}

/** The stored messages to show while `outgoing` is still on screen. A thread read that started
    before the recruiter sent can come back after the API stored their message (and maybe part of
    the reply), and showing both would put the message on screen twice. So the last stored message
    of theirs with the same text, and everything after it, waits for the read after the reply. */
export function withoutOutgoing(messages: Message[], outgoing: Outgoing | null): Message[] {
  if (!outgoing) return messages;
  for (let i = messages.length - 1; i >= 0; i--) {
    const m = messages[i]!;
    if (m.speaker === "user" && m.body === outgoing.body) return messages.slice(0, i);
  }
  return messages;
}

/** Fold a fresh latest page into the messages on screen: older pages already loaded stay in
    front, and anything in the page replaces what was there. */
export function mergeLatest(current: readonly Message[], page: readonly Message[]): Message[] {
  if (page.length === 0) return [...current];
  const inPage = new Set(page.map((m) => m.id));
  const first = page[0]!.created_at;
  return [...current.filter((m) => !inPage.has(m.id) && m.created_at < first), ...page];
}

/** The messages in `next` that `current` doesn't have. */
export function arrivals(current: readonly Message[], next: readonly Message[]): Message[] {
  const seen = new Set(current.map((m) => m.id));
  return next.filter((m) => !seen.has(m.id));
}

export type SendResult = { ok: true } | { ok: false; error: string };

export type ConversationOptions = {
  onReplyDone?: (cards: CardRef[]) => void;
  /** Messages that arrived on a poll, not from the recruiter's own send. */
  onArrived?: (messages: Message[]) => void;
  /** Read the latest page this often (ms) while the tab is visible; 0 or unset to not poll. */
  pollMs?: number;
};

export function useConversation(searchId: string | null, options: ConversationOptions = {}) {
  const [state, setState] = useState<ConversationState>({
    status: "loading",
    error: null,
    messages: [],
    hasEarlier: false,
    loadingEarlier: false,
    earlierError: null,
    outgoing: null,
    reply: null,
    sending: false,
  });
  const before = useRef<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  const onReplyDone = useRef(options.onReplyDone);
  const onArrived = useRef(options.onArrived);
  const current = useRef(state);
  useEffect(() => {
    onReplyDone.current = options.onReplyDone;
    onArrived.current = options.onArrived;
    current.current = state;
  });

  const loadLatest = useCallback(
    async (signal?: AbortSignal) => {
      const page = await listMessages(searchId, null, signal);
      before.current = page.before;
      return page;
    },
    [searchId],
  );

  const reload = useCallback(() => {
    setState((s) => ({ ...s, status: "loading", error: null }));
    const controller = new AbortController();
    loadLatest(controller.signal)
      .then((page) =>
        setState((s) => ({
          ...s,
          status: "ready",
          messages: withoutOutgoing(page.messages, s.outgoing),
          hasEarlier: page.before !== null,
          error: null,
        })),
      )
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setState((s) => ({ ...s, status: "failed", error }));
      });
    return controller;
  }, [loadLatest]);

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
      if (inFlight || s.status !== "ready" || s.sending || s.outgoing) return;
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      const controller = new AbortController();
      inFlight = controller;
      listMessages(searchId, null, controller.signal)
        .then((page) => {
          if (controller.signal.aborted) return;
          const now = current.current;
          // A send that started meanwhile reads the thread itself when it's done.
          if (now.sending || now.outgoing) return;
          const fresh = arrivals(now.messages, page.messages);
          if (fresh.length === 0) return;
          setState((st) => ({ ...st, messages: mergeLatest(st.messages, page.messages) }));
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
      const page = await listMessages(searchId, before.current);
      before.current = page.before;
      setState((s) => ({
        ...s,
        loadingEarlier: false,
        messages: prependPage(page.messages, s.messages),
        hasEarlier: page.before !== null,
      }));
    } catch (error) {
      setState((s) => ({ ...s, loadingEarlier: false, earlierError: describeError(error, "Earlier messages couldn't be loaded.") }));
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
      let started = false;
      try {
        await streamMessage(
          { search_id: searchId ?? undefined, body, files: files.length ? files.map((f) => f.key) : undefined },
          (event) => {
            started = true;
            reply = applyEvent(reply, event);
            setState((s) => ({ ...s, reply }));
          },
          controller.signal,
        );
      } catch (error) {
        if (controller.signal.aborted) return { ok: true };
        if (!started) {
          // Refused before anything was stored: take the message back so it can be sent again.
          setState((s) => ({ ...s, outgoing: null, reply: null, sending: false }));
          return { ok: false, error: describeError(error, "Your message couldn't be sent. Try again.") };
        }
        reply = applyEvent(reply, { event: "error", text: "" });
        setState((s) => ({ ...s, reply }));
      }
      if (controller.signal.aborted) return { ok: true };
      // The stream is over: read what the API stored. A failed reply stays on screen with its
      // error until the next message.
      try {
        const page = await loadLatest(controller.signal);
        setState((s) => ({
          ...s,
          status: "ready",
          messages: page.messages,
          hasEarlier: page.before !== null,
          outgoing: null,
          // A failure without a notice isn't in the stored thread, so it stays on screen.
          reply: reply.error && !reply.noticed ? { ...reply, text: "", cards: [] } : null,
          sending: false,
        }));
      } catch {
        if (controller.signal.aborted) return { ok: true };
        setState((s) => ({ ...s, sending: false }));
      }
      onReplyDone.current?.(reply.cards);
      return { ok: true };
    },
    [searchId, loadLatest],
  );

  return { state, send, loadEarlier, reload };
}
