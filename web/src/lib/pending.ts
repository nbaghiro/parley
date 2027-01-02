/* Starting a search from a first message (New search, and Today until its own thread arrives):
   create the draft with POST /api/searches, then open its thread, which sends the message there
   so the reply streams in the conversation it belongs to. The message waits here, in memory,
   between the two screens. */

import { flushSync } from "react-dom";

import { createSearch, type Upload } from "@/lib/api/conversation";
import { navigate } from "@/lib/router";
import { reloadSearches } from "@/lib/searches";
import { prefersReducedMotion } from "@/ui/theme";

interface PendingMessage {
    body: string;
    files: Upload[];
}

const pending = new Map<string, PendingMessage>();

function setPendingMessage(searchId: string, message: PendingMessage): void {
    pending.set(searchId, message);
}

/** The message waiting for this search, once: a reload doesn't send it twice. */
export function takePendingMessage(searchId: string): PendingMessage | null {
    const message = pending.get(searchId) ?? null;
    pending.delete(searchId);
    return message;
}

/** Create a draft search and go to it with the message ready to send. Rejects with the API's
    error when the search can't be created. */
export async function startSearch(
    message: PendingMessage,
    create: typeof createSearch = createSearch,
): Promise<string> {
    const search = await create();
    setPendingMessage(search.id, message);
    reloadSearches().catch(() => undefined);
    // The composer glides from the middle of New search to the bottom of the new thread: it
    // carries `view-transition-name: composer` (thread/Composer.tsx), so the browser moves it.
    // Without the View Transitions API, or when the visitor asks for less motion, it just moves.
    const open = () => {
        navigate(`/searches/${encodeURIComponent(search.id)}`);
    };
    if (!("startViewTransition" in document) || prefersReducedMotion()) {
        open();
    } else {
        document.startViewTransition(() => {
            flushSync(open);
        });
    }
    return search.id;
}
