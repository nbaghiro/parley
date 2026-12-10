/* Parley's reply, revealed at a reading pace. Providers stream at different grains: Claude sends
   a few words at a time, Gemini whole sentences or paragraphs at once. Shown as they arrive, a
   reply would jump in blocks, so the text on screen follows what has arrived at a steady pace
   that speeds up with how far behind it is, and a card appears once the text that came before
   it is on screen. Under reduced motion everything shows as it arrives. */

import type { CardRef } from "@/lib/api/conversation";

import type { StreamingReply } from "./useConversation";

/** Characters a second with nothing waiting. */
const BASE_CPS = 70;
/** How fast a backlog drains: the pace adds this many characters a second per character
    waiting, so a backlog of any size is on screen in well under a second and a half. */
const CATCH_UP = 2.5;
const FRAME_MS = 24;
/** A step ends at the next space when one is this close, so words don't appear half typed. */
const WORD = 14;

/** How much of `target` to show after `dtMs`, given `shown` characters are on screen now. */
export function revealStep(shown: number, target: string, dtMs: number): number {
  const backlog = target.length - shown;
  if (backlog <= 0) return target.length;
  const cps = BASE_CPS + backlog * CATCH_UP;
  let next = Math.min(target.length, shown + Math.max(1, Math.round((cps * dtMs) / 1000)));
  if (next < target.length) {
    const space = target.indexOf(" ", next);
    if (space !== -1 && space - next <= WORD) next = space;
  }
  return next;
}

export type Pacer = {
  /** The reply as received so far. */
  update: (reply: StreamingReply) => void;
  /** Resolves once everything received is on screen. */
  drained: () => Promise<void>;
  stop: () => void;
};

/** Paces `reply` onto the screen through `show`. With `instant`, every update shows at once. */
export function pacer(show: (reply: StreamingReply) => void, { instant = false } = {}): Pacer {
  let target: StreamingReply | null = null;
  let shown = 0;
  // Where in the text each card arrived: it appears once the text up to there is shown.
  const at = new Map<string, number>();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let last = 0;
  let waiting: (() => void)[] = [];

  const done = () => !target || shown >= target.text.length;
  const view = (): StreamingReply => {
    const t = target as StreamingReply;
    const cards: CardRef[] = t.cards.filter((c) => (at.get(c.ref) ?? 0) <= shown);
    return { ...t, text: t.text.slice(0, shown), cards };
  };
  const release = () => {
    const list = waiting;
    waiting = [];
    list.forEach((resolve) => resolve());
  };
  const tick = () => {
    if (!target) return;
    const now = Date.now();
    shown = revealStep(shown, target.text, now - last);
    last = now;
    show(view());
    if (done()) {
      timer = undefined;
      release();
    } else {
      timer = setTimeout(tick, FRAME_MS);
    }
  };

  return {
    update(reply) {
      for (const c of reply.cards) if (!at.has(c.ref)) at.set(c.ref, reply.text.length);
      target = reply;
      if (instant) shown = reply.text.length;
      if (done()) {
        show(view());
        release();
      } else if (timer === undefined) {
        // A reply that's already partly shown carries on from there; a new one starts a step
        // later, so its first words don't land in the same frame as the typing dots leaving.
        last = Date.now();
        timer = setTimeout(tick, FRAME_MS);
      }
    },
    drained: () => (done() ? Promise.resolve() : new Promise((resolve) => waiting.push(resolve))),
    stop() {
      clearTimeout(timer);
      timer = undefined;
      release();
    },
  };
}

/** True when the reply should show as it arrives: reduced motion, or the unit tests. */
export function revealInstantly(): boolean {
  if (import.meta.env.MODE === "test") return true;
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true;
}
