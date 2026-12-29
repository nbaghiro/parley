import { createContext, type ReactNode } from "react";

import type { CardOut } from "@/lib/api/conversation";

/** What every card component gets: its data, and a way to run one of its actions. `act`
    resolves with the refreshed card (already in place) or rejects with the API's error. */
export interface CardProps<C extends CardOut = CardOut> {
    card: C;
    act: (verb: string, args?: Record<string, unknown>) => Promise<CardOut>;
}

/** Lets the screen around a card hear about actions, so it can refresh what the card changed
    elsewhere (the sidebar, the top bar, "About this search"), and lets a card ask for a
    candidate's sheet. Without `onOpenCandidate` the sheet opens through the URL. */
export interface CardEvents {
    onActed?: (card: CardOut, verb: string) => void;
    onOpenCandidate?: (candidateId: string) => void;
}

export const CardEventsContext = createContext<CardEvents>({});

/** Where a card is drawn. In the candidate sheet the person card fills the sheet instead of
    sitting in a card frame, and its close button belongs to the sheet. `extra` is drawn under
    the person's details in the sheet (their drafts and messages). */
interface CardPlacement {
    place: "thread" | "sheet";
    onClose?: () => void;
    extra?: ReactNode;
}

export const CardPlacementContext = createContext<CardPlacement>({ place: "thread" });
