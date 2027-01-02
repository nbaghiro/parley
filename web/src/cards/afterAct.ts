import type { CardOut } from "@/lib/api/conversation";
import { cardStore, relatedTo, type CardStore } from "@/lib/cards";
import { reloadSearches } from "@/lib/searches";

/** Card types whose actions answer a decision, so the needs counts and status lines move. */
const DECIDING = new Set([
    "people",
    "person",
    "draft",
    "reply",
    "proposal",
    "connection",
    "plan",
    "resume",
]);

/** After an action: reload the other cards it changed (approving someone on the people card
    changes their person card, and the reverse) and the sidebar's counts and status lines. */
export function afterAct(card: CardOut, store: CardStore = cardStore): void {
    store.refresh((key) => key !== card.key && relatedTo(card.type, key));
    if (DECIDING.has(card.type)) reloadSearches().catch(() => undefined);
}
