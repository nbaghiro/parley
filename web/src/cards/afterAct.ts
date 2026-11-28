import type { CardOut } from "@/lib/api/conversation";
import { cardStore, relatedTo, type CardStore } from "@/lib/cards";
import { reloadSearches } from "@/lib/searches";

/** After an action: reload the other cards it changed (approving someone on the people card
    changes their person card, and the reverse) and the sidebar's needs counts. */
export function afterAct(card: CardOut, store: CardStore = cardStore): void {
  store.refresh((key) => key !== card.key && relatedTo(card.type, key));
  if (card.type === "people" || card.type === "person") void reloadSearches();
}
