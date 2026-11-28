import { createContext } from "react";

import type { CardOut } from "@/lib/api/conversation";

/** What every card component gets: its data, and a way to run one of its actions. `act`
    resolves with the refreshed card (already in place) or rejects with the API's error. */
export type CardProps = {
  card: CardOut;
  act: (verb: string, args?: Record<string, unknown>) => Promise<CardOut>;
};

/** Lets the screen around a card hear about actions, so it can refresh what the card changed
    elsewhere (the sidebar, the top bar, "About this search"). */
export type CardEvents = { onActed?: (card: CardOut, verb: string) => void };

export const CardEventsContext = createContext<CardEvents>({});
